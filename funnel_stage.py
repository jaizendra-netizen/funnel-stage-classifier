#!/usr/bin/env python3
"""funnel-stage-classifier: label leads as lead, MQL, SAL, SQL or opportunity from your own definitions.

Standard library only. The definitions follow the plain-language ones in the post linked from the README:
an MQL is a threshold on fit and engagement, an SQL is a lead a salesperson has talked to and agreed is worth
pursuing against a qualification checklist, and an opportunity is a qualified deal with an identified need,
a value and an expected close date. Every threshold is an input: nothing here has a built-in number.
"""
import argparse
import csv
import sys
from collections import OrderedDict, defaultdict

FRAMEWORKS = {
    "bant": ["budget", "authority", "need", "timeline"],
    "meddic": ["metrics", "economic_buyer", "decision_criteria", "decision_process", "identified_pain", "champion"],
}
STAGES = ["lead", "mql", "sal", "sql", "opportunity"]
TRUE = {"yes", "y", "true", "1", "x"}


def truthy(v):
    return str(v or "").strip().lower() in TRUE


def number(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


class Config:
    def __init__(self, fit_min, engagement_min, framework="bant", criteria=None, use_sal=False,
                 opportunity_after="discovery", columns=None):
        self.fit_min = fit_min
        self.engagement_min = engagement_min
        if criteria:
            self.criteria = list(criteria)
            self.framework = "custom"
        else:
            if framework not in FRAMEWORKS:
                raise ValueError("unknown framework %r (use bant, meddic or --criteria)" % framework)
            self.criteria = FRAMEWORKS[framework]
            self.framework = framework
        if opportunity_after not in ("discovery", "budget"):
            raise ValueError("opportunity_after must be discovery or budget")
        self.use_sal = use_sal
        self.opportunity_after = opportunity_after
        self.columns = columns or {}

    def col(self, name):
        return self.columns.get(name, name)


def get(row, cfg, name):
    return row.get(cfg.col(name), "")


def classify(row, cfg):
    """Return (stage, reason). The highest stage whose definition the row meets wins."""
    # Opportunity: identified need + value + expected close date (+ confirmed budget if the team waits for it).
    need = truthy(get(row, cfg, "need"))
    value = number(get(row, cfg, "value"))
    close = str(get(row, cfg, "close_date")).strip()
    budget_ok = cfg.opportunity_after != "budget" or truthy(get(row, cfg, "budget"))
    talked = truthy(get(row, cfg, "sales_conversation"))
    if talked and need and value is not None and close and budget_ok:
        rule = "need identified, value and close date present"
        if cfg.opportunity_after == "budget":
            rule += ", budget confirmed"
        return "opportunity", rule
    # SQL: sales spoke to the lead and every criterion of the chosen checklist is met.
    if talked:
        missing = [c for c in cfg.criteria if not truthy(get(row, cfg, c))]
        if not missing:
            return "sql", "conversation held and all %s criteria met" % cfg.framework
        sql_gap = "conversation held but %s not met: %s" % (cfg.framework, ", ".join(missing))
    else:
        sql_gap = None
    # SAL: sales accepted the lead but has not qualified it yet (only for teams that use the stage).
    if cfg.use_sal and truthy(get(row, cfg, "sales_accepted")):
        return "sal", "accepted by sales, not yet qualified" + ("; " + sql_gap if sql_gap else "")
    # MQL: fit and engagement both at or above the thresholds you set.
    fit = number(get(row, cfg, "fit_score"))
    eng = number(get(row, cfg, "engagement_score"))
    if fit is not None and eng is not None and fit >= cfg.fit_min and eng >= cfg.engagement_min:
        reason = "fit %g >= %g and engagement %g >= %g" % (fit, cfg.fit_min, eng, cfg.engagement_min)
        return "mql", reason + ("; " + sql_gap if sql_gap else "")
    why = []
    if fit is None:
        why.append("no fit_score")
    elif fit < cfg.fit_min:
        why.append("fit %g below %g" % (fit, cfg.fit_min))
    if eng is None:
        why.append("no engagement_score")
    elif eng < cfg.engagement_min:
        why.append("engagement %g below %g" % (eng, cfg.engagement_min))
    return "lead", "; ".join(why) or "below the MQL line"


def incomplete_opportunity(row, cfg):
    """A row the CRM already calls an opportunity but that lacks the parts of the definition."""
    if str(get(row, cfg, "crm_stage")).strip().lower() != "opportunity":
        return None
    missing = []
    if not truthy(get(row, cfg, "need")):
        missing.append("identified need")
    if number(get(row, cfg, "value")) is None:
        missing.append("value")
    if not str(get(row, cfg, "close_date")).strip():
        missing.append("close date")
    return missing or None


def run(rows, cfg):
    out, counts = [], OrderedDict((s, 0) for s in STAGES)
    flags = []
    for r in rows:
        stage, reason = classify(r, cfg)
        counts[stage] += 1
        res = dict(r)
        res["stage"], res["stage_reason"] = stage, reason
        crm = str(get(r, cfg, "crm_stage")).strip().lower()
        res["crm_mismatch"] = "yes" if crm and crm != stage else ""
        gap = incomplete_opportunity(r, cfg)
        if gap:
            flags.append((get(r, cfg, "name") or get(r, cfg, "id") or "?", "marked opportunity without " + ", ".join(gap)))
        out.append(res)
    summary = summarise(out, counts, cfg)
    summary["flags"] = flags
    return out, summary


def summarise(rows, counts, cfg):
    """Handoff view (accepted of sent) and an account view (how many departments engage)."""
    reached_mql = [r for r in rows if STAGES.index(r["stage"]) >= STAGES.index("mql")]
    accepted = [r for r in reached_mql if truthy(get(r, cfg, "sales_accepted")) or STAGES.index(r["stage"]) >= STAGES.index("sql")]
    accounts = defaultdict(set)
    for r in rows:
        acct = str(get(r, cfg, "account")).strip()
        dept = str(get(r, cfg, "department")).strip().lower()
        if acct and dept and number(get(r, cfg, "engagement_score")) is not None and \
                number(get(r, cfg, "engagement_score")) >= cfg.engagement_min:
            accounts[acct].add(dept)
    multi = {a: sorted(d) for a, d in accounts.items() if len(d) >= 2}
    return {"counts": counts, "mql_or_beyond": len(reached_mql), "accepted": len(accepted), "multi_department": multi,
            "total": len(rows)}


def render(summary):
    c = summary["counts"]
    lines = ["rows %d: %s" % (summary["total"], ", ".join("%s %d" % (k, v) for k, v in c.items()))]
    lines.append("handoff: sales accepted %d of %d sent as MQL or beyond" % (summary["accepted"], summary["mql_or_beyond"]))
    if summary["multi_department"]:
        for a, d in sorted(summary["multi_department"].items()):
            lines.append("account %s: engaged from %d departments (%s)" % (a, len(d), ", ".join(d)))
    else:
        lines.append("accounts engaged from two or more departments: none")
    for who, msg in summary["flags"]:
        lines.append("flag: %s %s" % (who, msg))
    return "\n".join(lines)


DEFINITIONS = """MQL: someone whose fit and engagement both clear the thresholds you set. A line a company drew, not a type of person.
SAL (optional): sales accepted the lead as worth contacting. Accepting is not qualifying.
SQL: sales has spoken to the lead and agreed it is worth pursuing against a checklist (BANT, MEDDIC or your own).
Opportunity: a qualified deal with an identified need, a value and an expected close date in the CRM.
When a deal becomes an opportunity varies: after a first discovery call, or only once budget is confirmed."""


def parse_map(pairs):
    cols = {}
    for p in pairs or []:
        if "=" not in p:
            raise ValueError("--map expects logical=Header, got %r" % p)
        k, v = p.split("=", 1)
        cols[k.strip()] = v.strip()
    return cols


def main(argv=None):
    ap = argparse.ArgumentParser(description="Classify leads as lead, MQL, SAL, SQL or opportunity from your own thresholds.")
    ap.add_argument("csv", nargs="?", help="input CSV")
    ap.add_argument("-o", "--out", help="write the classified CSV here (default: stdout summary only)")
    ap.add_argument("--fit-min", type=float, help="minimum fit_score for an MQL (required)")
    ap.add_argument("--engagement-min", type=float, help="minimum engagement_score for an MQL (required)")
    ap.add_argument("--framework", default="bant", choices=sorted(FRAMEWORKS), help="qualification checklist for SQL")
    ap.add_argument("--criteria", help="comma list of your own yes/no columns, replaces --framework")
    ap.add_argument("--sal", action="store_true", help="use the sales accepted lead stage between MQL and SQL")
    ap.add_argument("--opportunity-after", default="discovery", choices=["discovery", "budget"],
                    help="create opportunities after a discovery conversation, or only once budget is yes")
    ap.add_argument("--map", action="append", metavar="logical=Header", help="map a logical column to your CSV header")
    ap.add_argument("--definitions", action="store_true", help="print the stage definitions and exit")
    a = ap.parse_args(argv)
    if a.definitions:
        print(DEFINITIONS)
        return 0
    if not a.csv or a.fit_min is None or a.engagement_min is None:
        ap.error("csv, --fit-min and --engagement-min are required (the thresholds are yours to choose)")
    try:
        cfg = Config(a.fit_min, a.engagement_min, a.framework,
                     [c.strip() for c in a.criteria.split(",")] if a.criteria else None,
                     a.sal, a.opportunity_after, parse_map(a.map))
    except ValueError as e:
        ap.error(str(e))
    with open(a.csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out, summary = run(rows, cfg)
    if a.out and out:
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
            w.writeheader()
            w.writerows(out)
    print(render(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
