import datetime as dt
from decimal import Decimal

import pytest
import yaml

from fpa import bankrec
from fpa.adapters import camt053
from fpa.models import run_models
from fpa.warehouse import Config, connect, ingest


def stmt(ns="08", entries="", opening=("PRCD", "1000.00", "CRDT"), closing=("1000.00", "CRDT"), n=None, total=None, seq=7):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.{ns}"><BkToCstmrStmt>
<GrpHdr><MsgId>M1</MsgId><CreDtTm>2026-03-18T06:00:00</CreDtTm></GrpHdr>
<Stmt><Id>S1</Id><ElctrncSeqNb>{seq}</ElctrncSeqNb>
<Acct><Id><Othr><Id>4410028811</Id></Othr></Id></Acct>
<Bal><Tp><CdOrPrtry><Cd>{opening[0]}</Cd></CdOrPrtry></Tp><Amt Ccy="USD">{opening[1]}</Amt><CdtDbtInd>{opening[2]}</CdtDbtInd><Dt><Dt>2026-03-16</Dt></Dt></Bal>
<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="USD">{closing[0]}</Amt><CdtDbtInd>{closing[1]}</CdtDbtInd><Dt><Dt>2026-03-17</Dt></Dt></Bal>
{f'<TxsSummry><TtlNtries><NbOfNtries>{n}</NbOfNtries><Sum>{total}</Sum></TtlNtries></TxsSummry>' if n is not None else ''}
{entries}
</Stmt></BkToCstmrStmt></Document>"""


def ntry(amt, ind, sts="<Sts><Cd>BOOK</Cd></Sts>", code=("PMNT", "RCDT", "ACDT"), prtry="165", details="", extra=""):
    p = f"<Prtry><Cd>{prtry}</Cd><Issr>BAI</Issr></Prtry>" if prtry else ""
    return (f"<Ntry><Amt Ccy=\"USD\">{amt}</Amt><CdtDbtInd>{ind}</CdtDbtInd>{extra}{sts}<BookgDt><Dt>2026-03-17</Dt></BookgDt>"
            f"<AcctSvcrRef>E{amt}</AcctSvcrRef><BkTxCd><Domn><Cd>{code[0]}</Cd><Fmly><Cd>{code[1]}</Cd><SubFmlyCd>{code[2]}</SubFmlyCd>"
            f"</Fmly></Domn>{p}</BkTxCd><NtryDtls>{details}</NtryDtls></Ntry>")


def tx(ref, amt=None, ustrd="", chq=""):
    a = f"<AmtDtls><TxAmt><Amt Ccy=\"USD\">{amt}</Amt></TxAmt></AmtDtls>" if amt else ""
    c = f"<ChqNb>{chq}</ChqNb>" if chq else ""
    u = f"<RmtInf><Ustrd>{ustrd}</Ustrd></RmtInf>" if ustrd else ""
    return f"<TxDtls><Refs><AcctSvcrRef>{ref}</AcctSvcrRef>{c}</Refs>{a}{u}</TxDtls>"


BATCH = ntry("300.00", "CRDT", details=tx("R1", "100.00", "HCCLAIMPMT TRN*1*AAA*1") + tx("R2", "200.00", "HCCLAIMPMT TRN*1*BBB*1"))


def test_batch_is_split_pending_skipped_and_balance_lands_on_closing():
    entries = (BATCH + ntry("50.00", "DBIT", code=("PMNT", "ICHQ", "CCHQ"), prtry="475", details=tx("R3", chq="1049"))
               + ntry("999.00", "CRDT", sts="<Sts><Cd>PDNG</Cd></Sts>"))
    h, t, d, err = camt053.parse(stmt(entries=entries, closing=("1250.00", "CRDT"), n=2, total="350.00"))
    assert err == [] and h["version"] == "08"
    assert [(x["amount"], x["description"]) for x in t] == [
        (Decimal("100.00"), "ACH CREDIT HCCLAIMPMT TRN*1*AAA*1"), (Decimal("200.00"), "ACH CREDIT HCCLAIMPMT TRN*1*BBB*1"),
        (Decimal("-50.00"), "CHECK 1049")]
    assert t[0]["bank_ref"] == "R1" and t[-1]["balance"] == Decimal("1250.00")
    assert d[0]["seq_no"] == 7 and d[0]["pending_skipped"] == 1 and d[0]["opening"] == Decimal("1000.00")


def test_old_schema_text_status_opbd_debit_balance_iso_fallback_and_reversal():
    entries = (ntry("1200.00", "DBIT", sts="<Sts>BOOK</Sts>", code=("ACMT", "MDOP", "CHRG"), prtry="")
               + ntry("30.00", "DBIT", sts="<Sts>BOOK</Sts>", code=("PMNT", "RCHQ", "UPCQ"), prtry="555",
                      details=tx("R9", ustrd="RETURN REASON R01 NSF"), extra="<RvslInd>true</RvslInd>"))
    h, t, d, err = camt053.parse(stmt(ns="02", entries=entries, opening=("OPBD", "1000.00", "CRDT"), closing=("230.00", "DBIT")))
    assert err == [] and h["version"] == "02"
    assert t[0]["description"] == "ACCOUNT ANALYSIS FEE" and t[0]["type_code"] == "661"     # no BAI code: ISO domain used
    assert t[1]["description"] == "RETURNED DEPOSITED ITEM RETURN REASON R01 NSF" and t[1]["text"].endswith("[REVERSAL]")
    assert d[0]["closing"] == Decimal("-230.00") and t[-1]["balance"] == Decimal("-230.00")


def test_batch_without_per_transaction_amounts_stays_one_line():
    e = ntry("300.00", "CRDT", details=tx("R1", ustrd="TRN*1*AAA*1") + tx("R2", ustrd="TRN*1*BBB*1"))
    _, t, _, err = camt053.parse(stmt(entries=e, closing=("1300.00", "CRDT")))
    assert err == [] and len(t) == 1 and t[0]["amount"] == Decimal("300.00")


@pytest.mark.parametrize("doc,msg", [
    (stmt(entries=BATCH, closing=("1299.00", "CRDT")), "closing balance says"),
    (stmt(entries=BATCH, closing=("1300.00", "CRDT"), n=2, total="300.00"), "summary says 2 entries"),
    (stmt(entries=BATCH, closing=("1300.00", "CRDT"), n=1, total="301.00"), "summary sum"),
    (stmt(entries=BATCH.replace('Ccy="USD">300.00', 'Ccy="EUR">300.00'), closing=("1300.00", "CRDT")), "currency EUR"),
    ('<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x "y">]><Document/>', "refused"),
    ("<Document><BkToCstmrStmt>", "not well-formed"),
])
def test_bad_statements_are_refused(doc, msg):
    assert any(msg in e for e in camt053.parse(doc)[3])


@pytest.fixture(scope="module")
def camt(cfg, tmp_path_factory):
    c = {k: v for k, v in cfg.items() if k != "_base"}
    c.update(bank_source="camt053", warehouse=str(tmp_path_factory.mktemp("camt") / "camt.duckdb"))
    p = tmp_path_factory.mktemp("camtcfg") / "camt.yaml"
    p.write_text(yaml.safe_dump(c))
    ccfg = Config.load(p)
    con = connect(ccfg)
    rep = ingest(ccfg, con)
    run_models(con, ccfg)
    return con, ccfg, rep


def test_camt_and_bai2_give_the_same_bank_rec(closed, cfg, camt):
    con, _ = closed
    con2, ccfg, rep = camt
    assert rep["warnings"] == [] and con2.execute("SELECT count(*) FROM stg.bank").fetchone()[0] == 5552
    a, b = bankrec.reconcile(con, cfg), bankrec.reconcile(con2, ccfg)
    assert a["recs"] == b["recs"] and a["stats"] == b["stats"]
    assert sorted((e["entity"], e["amount"]) for e in a["exceptions"]) == sorted((e["entity"], e["amount"]) for e in b["exceptions"])
    assert len(a["exceptions"]) == 5


def test_camt_resend_and_sequence_gap(camt):
    con, ccfg, _ = camt
    assert con.execute("SELECT count(DISTINCT load_id) FROM raw.bank_statement_days WHERE as_of_date = '2026-02-17'").fetchone()[0] == 2
    con.execute("CREATE TEMP TABLE d_backup AS SELECT * FROM raw.bank_statement_days")
    try:
        con.execute("DELETE FROM raw.bank_statement_days WHERE account = '4410028845' AND as_of_date = '2026-04-14'")
        what = [e["what"] for e in bankrec.reconcile(con, ccfg)["exceptions"] if e["entity"] == "WEST" and "2026-04-1" in e["what"]]
        assert any("No bank statement received for 2026-04-14" in w for w in what)
        assert any("sequence jumps" in w and "1 statement(s) missing" in w for w in what)
    finally:
        con.execute("DELETE FROM raw.bank_statement_days")
        con.execute("INSERT INTO raw.bank_statement_days SELECT * FROM d_backup")
