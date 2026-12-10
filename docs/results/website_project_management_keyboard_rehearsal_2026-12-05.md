# Project workspace keyboard rehearsal

Date: 2026-12-05. Firefox headless opened the Projects view against a
disposable registered repository.

The browser verified that the Projects tab was selected and its panel was
labelled by the tab. ArrowRight moved focus and selection to Graph; Home
returned focus and selection to Projects. The Go to project control was
labelled, and keyboard selection followed by Open project focused the
registered project card. The project form controls present in the empty
project view had associated labels.

This is a focused keyboard and naming check for the project workspace. It is
not a complete accessibility audit and does not assess screen-reader output,
contrast, zoom/reflow across all views, or every dynamically generated
control.

A follow-up check verified that the first Tab reaches the visible-on-focus
“Skip to content” link, Enter transfers focus to the main content, and the
focused main region has the explicit 3-pixel focus ring. These keyboard
affordances were added to the console in the same change.
