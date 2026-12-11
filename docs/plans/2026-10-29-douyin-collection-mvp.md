# Douyin collection MVP implementation plan

**Goal:** Run a real local flow from a confirmed search request to Douyin search results, original work links, parsing and downloaded files.

**Architecture:** Keep the existing Flask UI, platform registry and downloader. Add a persistent collection coordinator and a Douyin browser provider using the application-owned browser profile. DeepSeek public search is an optional provider; it is not required for the browser MVP and never replaces authentication.

**Tech stack:** Python, Flask, Playwright, SQLite, existing HTML/CSS/JavaScript. No separate Agent desktop application is required.

## Contract and ownership

- `core/douyin_browser.py`: bounded browser search, actual result extraction, login/verification handoff, cancellation, browser parsing fallback. Own the browser in one thread; never nest the existing non-reentrant browser lock.
- `core/collection.py`: task planning, SQLite history, state transitions, candidate selection, download orchestration and explicit recovery after restart.
- `core/deepseek_search.py`: optional authenticated Search API, environment-based API key, structured public links only.
- `main.py`: `/api/collect` routes, input validation and current-origin protection for state changes.
- `web/collection.js`, `web/collection.css`, existing page: unified input, editable request, candidate selection, task progress and history.

## Implementation

1. Preserve the existing six platform routes and record a baseline test run.
2. Implement and test result normalization, exact work identity, query limits, preserving original URL parameters, and login/verification states.
3. Persist collection progress. Interrupted work requires explicit resume; completed candidates are not downloaded twice.
4. Reuse the existing adapter/task manager for downloads. Validate parsed work identity and actual media before reporting success.
5. Add the unified interface and wire the documented API contract.
6. Run unit/API regression tests and inspect the actual interface at desktop and narrow widths.
7. Exercise a real Douyin search and at least one actual download. Record search, parsing and file validation separately. If the site requests login or verification, keep an explicit user handoff; fixtures are never counted as live success.

## Scope and limits

- MVP search supports Douyin keywords and a bounded number of works. Unsupported time/ranking/semantic constraints must be surfaced for review.
- Login state remains on this computer. Cookies and private parsed media data are not returned in collection APIs or saved in task history.
- Existing file transfers cannot necessarily be interrupted immediately; cancellation must accurately describe its boundary.
- A public Search API hit is only a candidate. A rendered link is not proof of a downloadable file.
- Source changes are made in the current directory because it has no Git repository; no managed worktree or branch can be created from it yet.

## Validation

- `Python313/python.exe -m unittest discover -s tests -v`
- `node --check web/app.js` and `node --check web/collection.js`
- Live browser search, candidate/source comparison, selected download, media decode/format check and reload/history check.
