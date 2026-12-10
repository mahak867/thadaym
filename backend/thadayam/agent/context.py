"""Per-case context used by the router (date anchoring, identifier typing). Never crosses cases."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class CaseContext:
    case_id: int | None = None
    max_date: date | None = None
    min_date: date | None = None
    targets: list[str] = field(default_factory=list)  # CDR numbers, most rows first
    target_counts: dict[str, int] = field(default_factory=dict)  # CDR rows per target number
    accounts: set[str] = field(default_factory=set)
    imeis: set[str] = field(default_factory=set)
    caf_numbers: set[str] = field(default_factory=set)

    def identify(self, value: str) -> str | None:
        if value in self.accounts:
            return "ACCOUNT"
        if value in self.imeis:
            return "IMEI"
        return None


def build_context(conn, case_id: int) -> CaseContext:
    """Collect the dates, numbers, accounts and IMEIs present in one case."""
    q = lambda sql: conn.execute(sql, (case_id,)).fetchall()  # noqa: E731
    dates = conn.execute(
        """SELECT least(
                (SELECT min(start_ts)::date FROM cdr WHERE case_id=%s), (SELECT min(txn_ts)::date FROM bank_txn WHERE case_id=%s),
                (SELECT min(start_ts)::date FROM ipdr WHERE case_id=%s)) AS lo,
              greatest(
                (SELECT max(start_ts)::date FROM cdr WHERE case_id=%s), (SELECT max(txn_ts)::date FROM bank_txn WHERE case_id=%s),
                (SELECT max(start_ts)::date FROM ipdr WHERE case_id=%s)) AS hi""", (case_id,) * 6).fetchone()
    ctx = CaseContext(case_id=case_id, min_date=dates["lo"], max_date=dates["hi"])
    tg = q("SELECT target_no, count(*) AS n FROM cdr WHERE case_id=%s GROUP BY 1 ORDER BY count(*) DESC, 1")
    ctx.targets = [r["target_no"] for r in tg]
    ctx.target_counts = {r["target_no"]: r["n"] for r in tg}
    rows = conn.execute("""SELECT account_no AS v FROM bank_txn WHERE case_id=%s UNION
                           SELECT counterparty FROM bank_txn WHERE case_id=%s AND counterparty ~ '^[0-9]{9,18}$'""", (case_id, case_id)).fetchall()
    ctx.accounts = {r["v"] for r in rows}
    ctx.imeis = {r["v"] for r in conn.execute(
        """SELECT imei AS v FROM cdr WHERE case_id=%s AND imei IS NOT NULL UNION SELECT imei FROM ipdr WHERE case_id=%s AND imei IS NOT NULL
           UNION SELECT imei_at_activation FROM caf WHERE case_id=%s AND imei_at_activation IS NOT NULL""", (case_id,) * 3).fetchall()}
    ctx.caf_numbers = {r["msisdn"] for r in q("SELECT msisdn FROM caf WHERE case_id=%s")}
    return ctx
