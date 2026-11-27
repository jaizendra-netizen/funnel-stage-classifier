# funnel-stage-classifier

A small Python CLI that labels each row of a lead CSV as **lead, MQL, SAL, SQL or opportunity**, using the plain-language
definitions from the post [MQL vs SQL vs Opportunity: What Do These Terms Actually Mean?](https://www.onegtmlab.dev/blog/mql-vs-sql-vs-opportunity-what-do-these-terms-actually-mean).
Standard library only, Python 3.8+.

The post's point is that these three terms are **thresholds, not categories**, and that every company draws the lines in a
different place. So this tool has no built-in numbers. You choose the thresholds, the qualification checklist and when an
opportunity gets created, and the tool applies them the same way to every row and tells you why each row landed where it did.

## Definitions it applies

| Stage | Rule in this tool |
| --- | --- |
| lead | below the MQL line, reason given (`fit 40 below 70`) |
| MQL | `fit_score >= --fit-min` and `engagement_score >= --engagement-min` |
| SAL (optional, `--sal`) | `sales_accepted` is yes; accepting is not qualifying |
| SQL | a sales conversation happened and every criterion of the chosen checklist is yes |
| opportunity | conversation held, `need` is yes, `value` and `close_date` filled (and `budget` yes with `--opportunity-after budget`) |

Checklists: `--framework bant` (budget, authority, need, timeline), `--framework meddic` (metrics, economic_buyer,
decision_criteria, decision_process, identified_pain, champion) or your own yes/no columns with `--criteria pain,owner`.
A lead that clears BANT may not clear MEDDIC, which is why conversion rates calculated on different checklists are not
comparable. `--opportunity-after discovery|budget` mirrors the two timings the post describes: some teams create the
opportunity after a first discovery call, others wait for confirmed budget.

## Use

```bash
python3 funnel_stage.py examples/leads.csv --fit-min 70 --engagement-min 30 --sal -o classified.csv
```

```
rows 7: lead 3, mql 1, sal 2, sql 0, opportunity 1
handoff: sales accepted 3 of 4 sent as MQL or beyond
account Northwind Example: engaged from 2 departments (marketing, sales)
flag: Gus marked opportunity without identified need, value, close date
```

(`70` and `30` are example values for the sample file; the thresholds are yours.)

`classified.csv` is the input plus `stage`, `stage_reason` and `crm_mismatch` (set when a `crm_stage` column disagrees).

The summary follows the post's four suggestions:

1. **Definitions side by side**: `--definitions` prints them, and `stage_reason` shows which rule fired.
2. **Measure the handoff, not the volume**: "sales accepted 3 of 4" shows the numerator and the denominator.
3. **Score the account, not just the contact**: accounts with engaged people from two or more departments are listed.
4. **Behaviour that costs the buyer something** is something you encode in `engagement_score`; the tool only applies the threshold.

Rows the CRM calls an opportunity without an identified need, a value or a close date are flagged.
Use `--map fit_score=Fit --map engagement_score=Eng` to map your own CSV headers.

## Test

```bash
python3 -m unittest discover -s test -v
```

MIT licensed.
