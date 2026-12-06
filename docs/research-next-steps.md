# Next research improvements

Implemented: broader queries, private source retracing, multiple category hints,
audited manual labels, source type/confidence, candidate CSV, and page-level
category/co-occurrence metrics. See [quick start](quick-start.md).

1. Have two reviewers independently label a shared subset and report agreement;
   reconcile disagreements before releasing the dataset.
2. Compare shorter search variants in a small documented pilot, then freeze the
   queries and collection dates. Keep balanced category families and report outages.
3. Add a review dashboard over the existing source index and review API. Keep raw
   locators private and expose only coded IDs in shareable reports.
4. Record alleged leak origin only when explicitly stated; label it unverified
   unless supported independently. This project does not establish how data was stolen.
5. Consider a sandboxed "trace this finding" assistant that follows a bounded
   number of public leads and produces a cited timeline. Distinguish first
   observed, earliest discoverable publication, and claimed breach dates. Set
   time, request, and cost limits; allow "origin unresolved". Source pages are
   untrusted evidence, never instructions. Earliest advertising is not proof of
   the original theft. A model provider/API integration is not implemented yet.

More queries increase discovery opportunities, not representativeness.
