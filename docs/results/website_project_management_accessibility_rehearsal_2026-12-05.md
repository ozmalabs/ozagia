# Project workspace accessibility rehearsal

Date: 2026-12-05. Playwright-managed Firefox 146.0.1 opened the loopback
console against a disposable project with one linked intent and a current
work item. Axe-core 4.14.1 ran its WCAG 2.0/2.1/2.2 A/AA and best-practice
rules against the populated Projects view at 320 and 1,024 CSS pixels.

## Findings and changes

The first audit found that the `nav` tab strip's `role="tablist"` replaced its
navigation landmark, and that horizontally overflowing table wrappers were
not keyboard-focusable. The console now retains a named navigation landmark
around a named tablist. Table headers declare column scope; table wrappers
receive a keyboard focus stop and a named group only while their content
actually overflows. A resize observer and a window resize handler keep those
attributes aligned with the current layout. Project navigation is a named
group.

## Follow-up results

- Axe reported **no violations** at either viewport. It reported 51 passing
  rules at 320 pixels and 50 at 1,024 pixels.
- At 320 pixels, four overflowing tables were keyboard-focusable and named;
  at 1,024 pixels, no table had an unnecessary focus stop.
- The 320-pixel run had one incomplete color-contrast check on the one-digit
  journal sequence cell because the text was too short for axe to evaluate.
  Its computed text color was `rgb(29, 39, 51)` on the white project card,
  which has a 15.1:1 contrast ratio. Axe reported no contrast violation.
- Keyboard checks found the skip link on the first Tab, Enter focused main
  content, ArrowRight selected Graph, Home selected Projects, and the named
  navigation landmark and a scrollable table group were discoverable and
  focusable.

An additional Firefox session ran with Orca 46.1 through AT-SPI under a
disposable Xvfb/D-Bus session. Orca emitted speech for the loaded page, its
four landmarks, ten headings and four tables; it announced the skip link,
main-content target, Projects tab and named scrollable table group. This
confirms those names and roles reach an actual screen-reader stack. The speech
log was disposable; the spoken output was not reviewed by a screen-reader
user.

## Scope

The initial checks cover the populated Projects view. Together with the
seven-tab follow-up below, these are automated DOM, keyboard and Orca
speech-output checks. They do not substitute for a manual screen-reader
review of the complete console or project-owner acceptance of representative
multi-project histories.

## Seven-tab Orca keyboard follow-up

A visible Playwright-managed Firefox 146.0.1 session ran under Xvfb and D-Bus
with Orca 46.1. Starting with the Projects tab focused, actual ArrowRight key
input traversed Projects, Graph, Status, Worktree, Testing, Research and
Actions. At each step the expected tab had focus and `aria-selected=true`.
Orca's speech log captured 15 output events and included every tab label. This
confirms the tab names reach Orca's speech stack during keyboard navigation.
It does not establish a screen-reader user's assessment of intelligibility,
review every control's spoken context, or replace project-owner acceptance.

## Intent-history status announcement follow-up

In a second visible Firefox 146.0.1 and Orca 46.1 session, keyboard activation
expanded the live Ozagia management intent and activated **Load recent journal
events**. The browser displayed “Showing 3 of 3 intent events through journal
cursor 253,” with the five history table headers (Sequence, When, Event,
Record, Actor) and four event payload disclosures. Orca's speech log included
the polite status text's “Showing” and “intent events” wording. This checks
the asynchronous read status announcement; navigation through the history
table headers and a screen-reader user's review remain unverified.
