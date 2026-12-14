# Textual to-do TUI

Run from the project root:

```sh
uv run python textual-tui
```

The interface is keyboard-only and follows the active Textual theme. Set
`TEXTUAL_THEME` before launch to choose one, for example:

```sh
TEXTUAL_THEME=everforest uv run python textual-tui
TEXTUAL_THEME=tamasm uv run python textual-tui
```

The `tamasm` theme uses a Catppuccin Mocha palette with a `#292c35`
background and `#84a8c6` highlights.

In normal mode, use `j`/`k` to move left/right between categories (wrapping at
either end), or `1`–`9` to switch directly. Use `a` to add a category, `d`
to delete the selected category, and `r` to move it to a numbered position.
Use `0` to open the date filter, `i` to enter select mode, and `Esc` to quit. The
app supports up to nine categories. In select mode, use `j`/`k` to move. Use
`a`, `v`, `d`, `x`, `e`, or `r` to add a to-do, view it, set its date, delete
it, edit it, or reorder it. `Esc` returns to normal mode. Category data keeps the
existing JSON structure: a list of objects with `id`, `categoryName`, and
`toDos` fields. New IDs are lowercase slugs from the category name (for
example, `To Do` becomes `to-do`); duplicate IDs are rejected. Categories after
the ninth entry are ignored by the app.

The date filter lists all dated to-dos in the selected range, sorted from
highest to lowest priority, with each to-do's category shown. By default, its
range starts on the current Monday and ends on Sunday, with extra weeks added
to the end when configured. While in the filter, press `w` to open the
default-range popup, use `+`/`-` to change the count and preview the dates, then
press `Enter` to save. The count appears only in the popup and is stored in
`default-range.json` beside the TUI code. Press `e` to choose a custom range in
the keyboard calendar; custom ranges remain session-only. The calendar uses
`h`/`l` to move by a day, `k`/`j` by a week, and `H`/`L` by a month. `Tab`
switches to and clears the endpoint you want to replace; `c` clears the whole
range and starts over at the start date. Press `Enter` to choose each endpoint;
after both are set, the filter updates. `Esc` cancels the calendar or returns
from the filter page. Use `j`/`k` to scroll through results.

In form modals, use `Tab` to move between fields and `Ctrl+S` to save. Details
support multiple lines; titles are single-line. `Esc` cancels a modal.

When adding a to-do, the optional date field opens the keyboard calendar on
`Enter`. In to-do select mode, `d` opens that calendar for the selected to-do;
press `c` in the calendar to clear its date and `Enter` to choose a date. Dates
are stored as `YYYY-MM-DD` and shown beside the priority as `15 Oct`.
