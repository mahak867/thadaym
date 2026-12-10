"""Cross-case identifier index (FR-2.4).

``rebuild`` refills the ``identifiers`` table for one case from the parsed CDR, IPDR,
CAF and bank rows so that phone numbers, IMEIs, accounts, UPI VPAs, IPs and names can
be matched across cases. Every identifier keeps the source table and row id so a match
can be cited.
"""
from __future__ import annotations

import re

from .parsers.narration import parse_narration

_ACCT = re.compile(r"^\d{9,18}$")

_SQL_PARTS = [
    # PHONE
    ("PHONE", "cdr", "target_no", "cdr"),
    ("PHONE", "cdr", "other_no", "cdr"),
    ("PHONE", "cdr", "fwd_to", "cdr"),
    ("PHONE", "caf", "msisdn", "caf"),
    ("PHONE", "ipdr", "msisdn", "ipdr"),
    # IMEI
    ("IMEI", "cdr", "imei", "cdr"),
    ("IMEI", "ipdr", "imei", "ipdr"),
    ("IMEI", "caf", "imei_at_activation", "caf"),
    # IP
    ("IP", "ipdr", "public_ip", "ipdr"),
    ("IP", "ipdr", "dst_ip", "ipdr"),
    # ACCOUNT (statement owner)
    ("ACCOUNT", "bank_txn", "account_no", "bank_txn"),
    # NAME
    ("NAME", "caf", "upper(regexp_replace(trim(name), '\\s+', ' ', 'g'))", "caf"),
]


def rebuild(conn, case_id: int) -> dict[str, int]:
    """Rebuild the identifiers of ``case_id`` (idempotent: deletes then re-inserts).

    Returns the number of identifiers per kind.
    """
    conn.execute("DELETE FROM identifiers WHERE case_id=%s", (case_id,))
    for kind, table, expr, src in _SQL_PARTS:
        col = expr
        conn.execute(
            f"""INSERT INTO identifiers (case_id, kind, value, src_table, src_row_id, file_id)
                SELECT case_id, %s, {col}, %s, id, file_id FROM {table}
                WHERE case_id=%s AND {col} IS NOT NULL AND {col} <> ''
                ON CONFLICT DO NOTHING""",
            (kind, src, case_id),
        )
    # bank holder names: one row per statement file
    conn.execute(
        """INSERT INTO identifiers (case_id, kind, value, src_table, src_row_id, file_id)
           SELECT DISTINCT ON (file_id, upper(holder_name)) case_id, 'NAME',
                  upper(regexp_replace(trim(holder_name), '\\s+', ' ', 'g')), 'bank_txn', id, file_id
           FROM bank_txn WHERE case_id=%s AND holder_name IS NOT NULL AND holder_name <> ''
           ORDER BY file_id, upper(holder_name), id
           ON CONFLICT DO NOTHING""",
        (case_id,),
    )
    # bank counterparties and narration-derived accounts / UPI VPAs (Python: regex parsing)
    rows = conn.execute(
        "SELECT id, file_id, counterparty, narration FROM bank_txn WHERE case_id=%s ORDER BY id", (case_id,)
    ).fetchall()
    out: list[tuple] = []
    for r in rows:
        found: set[tuple[str, str]] = set()
        cp = r["counterparty"]
        if cp:
            if _ACCT.match(cp):
                found.add(("ACCOUNT", cp))
            elif "@" in cp:
                found.add(("UPI", cp.lower()))
        if r["narration"]:
            pn = parse_narration(r["narration"])
            if pn.vpa:
                found.add(("UPI", pn.vpa))
            if pn.account and _ACCT.match(pn.account):
                found.add(("ACCOUNT", pn.account))
        for kind, value in found:
            out.append((case_id, kind, value, "bank_txn", r["id"], r["file_id"]))
    if out:
        conn.execute("""CREATE TEMP TABLE IF NOT EXISTS _ident_tmp (
                          case_id INT, kind TEXT, value TEXT, src_table TEXT, src_row_id BIGINT, file_id INT)""")
        conn.execute("TRUNCATE _ident_tmp")
        with conn.cursor() as cur:
            with cur.copy("COPY _ident_tmp (case_id, kind, value, src_table, src_row_id, file_id) "
                          "FROM STDIN") as cp_:
                for t in out:
                    cp_.write_row(t)
        conn.execute("""INSERT INTO identifiers (case_id, kind, value, src_table, src_row_id, file_id)
                        SELECT case_id, kind, value, src_table, src_row_id, file_id FROM _ident_tmp
                        ON CONFLICT DO NOTHING""")
        conn.execute("TRUNCATE _ident_tmp")
    counts = {r["kind"]: r["n"] for r in conn.execute(
        "SELECT kind, count(*) AS n FROM identifiers WHERE case_id=%s GROUP BY kind", (case_id,))}
    return counts
