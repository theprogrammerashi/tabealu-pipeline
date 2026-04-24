"""
Tableau Cloud REST API client.
Pulls Sheet1 view data via the tableauserverclient library.

NOTE: tableauserverclient is only needed when actually connecting to Tableau.
      The parse/normalise functions work standalone for tests and manual uploads.
"""
from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class RawTableauRow:
    """One parsed row from Tableau / Excel."""
    employer_id: int
    entered_date: date
    amount: Decimal
    type: str  # "Paid" or "FSA_requested"


def parse_date(raw: str) -> date:
    """Parse dates in multiple common formats."""
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%d/%m/%Y", "%m-%d-%Y", "%d-%m-%Y",
                "%m/%d/%y", "%d/%m/%y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Cannot parse date: '{raw}'")


def normalise_type(raw: str) -> str:
    """
    Normalise all known type variants to standard values.
    Handles: 'FSARequested', 'FSA requested', 'FSA_requested', 'fsa request', etc.
    """
    lower = raw.lower().strip().replace(" ", "").replace("_", "")
    if lower in ("paid",):
        return "Paid"
    if lower in ("fsarequested", "fsarequest"):
        return "FSA_requested"
    raise ValueError(f"Unknown transaction type: '{raw}'")


class TableauClient:
    """Wraps Tableau Cloud REST API to fetch Sheet1 transaction data."""

    def __init__(self) -> None:
        self.server_url = settings.TABLEAU_SERVER_URL
        self.site_id = settings.TABLEAU_SITE_ID
        self.token_name = settings.TABLEAU_TOKEN_NAME
        self.token_value = settings.TABLEAU_TOKEN_VALUE
        self.view_id = settings.TABLEAU_VIEW_ID

    def fetch_transactions(
        self, employer_id: int | None = None
    ) -> list[RawTableauRow]:
        """
        Connect to Tableau Cloud -> download CSV from the view -> parse rows.
        """
        try:
            import tableauserverclient as TSC
        except ImportError:
            raise ImportError(
                "tableauserverclient is not installed. "
                "Run: pip install tableauserverclient"
            )

        server, auth = self._connect(TSC)
        rows: list[RawTableauRow] = []

        try:
            with server.auth.sign_in(auth):
                view = server.views.get_by_id(self.view_id)

                csv_req = TSC.CSVRequestOptions()
                if employer_id is not None:
                    csv_req.vf("Employer ID", str(employer_id))

                server.views.populate_csv(view, csv_req)
                # TSC v0.34+ returns a generator; older versions return bytes
                csv_data = view.csv
                if hasattr(csv_data, '__next__') or (hasattr(csv_data, '__iter__') and not isinstance(csv_data, (bytes, str))):
                    csv_bytes = b"".join(chunk for chunk in csv_data)
                else:
                    csv_bytes = csv_data
                csv_content = csv_bytes.decode("utf-8")

                logger.debug("Raw CSV from Tableau:\n%s", csv_content[:500])
                reader = csv.DictReader(io.StringIO(csv_content))

                for row_num, row in enumerate(reader, start=1):
                    try:
                        parsed = self._parse_row(row)
                        if employer_id is not None and parsed.employer_id != employer_id:
                            continue
                        rows.append(parsed)
                    except (ValueError, InvalidOperation, KeyError) as exc:
                        logger.warning("Skipping row %d: %s (row=%s)", row_num, exc, row)

        except Exception:
            logger.exception("Failed to fetch from Tableau Cloud")
            raise

        logger.info("Fetched %d rows from Tableau Cloud", len(rows))
        return rows

    def _connect(self, TSC):
        auth = TSC.PersonalAccessTokenAuth(
            self.token_name, self.token_value, site_id=self.site_id
        )
        server = TSC.Server(self.server_url, use_server_version=True)
        return server, auth

    @staticmethod
    def _parse_row(row: dict) -> RawTableauRow:
        """Parse a single CSV dict row into a typed RawTableauRow."""
        # Employer ID — handle multiple column name variants
        emp_raw = (
            row.get("Employer ID")
            or row.get("Employer id")
            or row.get("employer_id")
            or row.get("employer id")
            or ""
        )
        emp_id = int(str(emp_raw).strip())

        # Amount — strip $, commas
        raw_amount = str(row.get("Amount", row.get("amount", ""))).strip()
        raw_amount = raw_amount.replace("$", "").replace(",", "").strip()
        amount = Decimal(raw_amount)
        if amount <= 0:
            raise ValueError(f"Amount must be positive, got {amount}")

        # Date — handle multiple column name variants
        raw_date = (
            row.get("Date")
            or row.get("Entered date")
            or row.get("entered_date")
            or row.get("date")
            or ""
        )
        raw_date = str(raw_date).strip()
        entered_date = parse_date(raw_date)

        # Type — handle FSARequested, FSA requested, etc.
        raw_type = str(row.get("Type", row.get("type", ""))).strip()
        tx_type = normalise_type(raw_type)

        return RawTableauRow(
            employer_id=emp_id, entered_date=entered_date,
            amount=amount, type=tx_type,
        )
