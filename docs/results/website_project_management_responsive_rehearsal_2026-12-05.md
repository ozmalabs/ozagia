# Project workspace responsive-width rehearsal

Date: 2026-12-05. Firefox headless rendered the Projects view with a
project-linked intent and active work item in a disposable repository.

The page had no document or body horizontal overflow at actual content
viewports of 500, 720, 768 and 1,024 CSS pixels. Requests for 320, 360, 375
and 488 pixels were clamped by this Firefox session to a 500-pixel content
viewport, so those runs do not establish phone-width behavior. Tables retain
their own scroll containers; this check measured page-level horizontal
overflow only.

## Follow-up at narrow CSS widths

A Playwright-managed Firefox 146.0.1 session then exercised the Projects view
against a disposable project with one linked intent and one current work
item (journal cursor 3). At exact CSS viewport widths of 320, 360, 375, 488,
500, 720 and 1,024 pixels, `documentElement.scrollWidth` and
`body.scrollWidth` matched `innerWidth`; the project card's `scrollWidth`
matched its `clientWidth`. The current work row remained visible at every
width. This resolves the earlier system-Firefox viewport-floor limitation for
the Projects view.

The rehearsal covers the Projects view and one current work row. It does not
verify every console tab, zoom/reflow, screen-reader behavior, or richer
representative project histories.

## All-view narrow-width follow-up

A Playwright-managed Firefox session opened the live six-project console and
checked all seven tabs at 320, 360, 375, 488, 500, 720 and 1,024 CSS pixels
(49 view/width combinations). The first pass found page-level overflow only
in Graph at 360 and 375 pixels. The cause was a long JSON aperture-cap
breakdown inside a notice; the notice text did not wrap. Adding
`overflow-wrap: anywhere` to notices keeps that diagnostic readable without
expanding the page. The repeated sweep found no document or body overflow in
any view/width combination. At narrow widths, overflowing project tables
remained in labelled, keyboard-focusable scroll containers. SHA-256 hashes
for all six registered journal paths were unchanged before and after the
rehearsal. This establishes viewport behavior for these rendered live states;
it does not establish screen-reader acceptance, zoom behavior, or project-owner
acceptance of representative histories.
