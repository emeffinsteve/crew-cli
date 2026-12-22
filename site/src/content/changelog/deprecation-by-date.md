---
title: A deprecated bill assignment points at a call the docs did not list
summary: assignTransactionToBillPaymentByDate is the replacement named by Crew's docs, and it was absent from the published mutation list.
date: "2026-12-04"
date_label: Before Dec 5, 2026 (ET)
feed: drift
chip: Deprecation
chip_variant: info
evidence: captured
order: 40
---

The published docs, as of the December 4 snapshot, deprecate `assignTransactionToBillPayment` and name the by-date mutation as the replacement. That replacement was not in the mutation list from that snapshot. It is in the web app index, and this CLI has run it.

On December 21, 2026 `assignTransactionToBillPayment` was removed from the published list. Eight other mutations that December 4 had marked deprecated were removed the same day. The December 21 drift log names them. One deprecated name from the count of 10 is still not recorded here, and it was not in that removal. The by-date replacement is still absent from the published mutation list.
