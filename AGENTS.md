# AGENTS.md

This file provides guidance to AI coding agents when working with code in this repository.

## Project Overview

This is a React-based Chinese learning companion application that integrates with Anki for spaced repetition flashcards. The app provides tools for studying Chinese characters, phrases, pronunciation (pinyin), and includes AI-powered features for generating practice content.

## Known Issues and Workarounds

### Vite Dependency Pre-bundling with React Compiler

**Issue**: When using `babel-plugin-react-compiler` with Vite, the automatic dependency discovery (`optimizeDeps.entries`) causes build errors. During the dependency scanning phase, esbuild cannot parse the JSX syntax in files that have been transformed by the React Compiler babel plugin.

**Workaround**: Dependencies must be explicitly listed in `vite.config.ts` under `optimizeDeps.include`. This ensures all dependencies are pre-bundled at startup, preventing mid-navigation reloads and module loading errors.

**What to do when seeing "new dependencies optimized" messages**:

1. Note the dependency name from the console message (e.g., "react-async-hook")
2. Add it to the `optimizeDeps.include` array in `vite.config.ts`
3. Clear the cache: `rm -rf node_modules/.vite .react-router`
4. Restart the dev server

This is a known limitation when combining React Compiler with Vite, and the explicit dependency list is the recommended approach.

## Development Setup Requirements

### Anki Setup

1. Install Anki desktop application
2. Install AnkiConnect addon (code: 2055492159)
3. Configure AnkiConnect with these CORS settings:

```json
{
  "webCorsOriginList": [
    "http://localhost",
    "http://localhost:3000",
    "http://localhost:5173"
  ]
}
```

### Local Media Clips

The `LocalMediaClips` Anki note type (`anki/local-media/`) plays video/audio
clips that live outside the repository. The dev server serves them - there is no
separate media server:

- Mounted at `http://127.0.0.1:5173/local-media/<RelativeFilePath>` by
  `vite_serve_media.ts` (dev server only).
- The directory is set with the `MEDIA_DIR` env var, inline
  (`MEDIA_DIR="~/clips" yarn dev`) or in `.env`. The default is in
  `vite.config.ts` (`DEFAULT_MEDIA_DIR`).
- Python scripts resolve clips through `utils/shared/media_paths.py`, which
  reads the same `MEDIA_DIR` env var (but not `.env`) and keeps its own copy of
  the default in sync with `vite.config.ts`. A note locates its clip only by
  `RelativeFilePath`; never store an absolute path on a note, since it goes
  stale as soon as the media directory is moved or renamed.
- A directory that does not exist is not an error: the dev server starts
  normally, logs `(missing, requests will 404)`, and those requests 404.
- The middleware implements HTTP `Range`/`206`. This is required, not an
  optimization: Anki's Chromium webview treats a clip served without Range
  support as non-seekable, which breaks the `trimDurationStart` seek in
  `front-template.html`. Never replace it with `python3 -m http.server`.
- After changing the templates, push them to Anki with
  `./anki/local-media/deploy.py`.


## File naming

Files are named using underscores as separators.

## Testing and Quality

- Python dependencies and dev tools are managed with **`uv`** (`uv sync`, `uv run ...`); standalone scripts in `utils/` use PEP 723 inline script metadata (`uv run --script`)
- ESLint configuration with TypeScript, React, and accessibility rules
- Type checking with `yarn check` (runs both of the following):
  - `yarn check:js`: TypeScript (`tsc`)
  - `yarn check:python`: Python, using **ty** (`uv run ty check --error-on-warning`, not mypy/pyright), scoped
    to `utils/` and `anki/` via `[tool.ty]` in `pyproject.toml`
- Linting with `yarn lint` (ESLint + Ruff); auto-fix with `yarn lint:fix`
- Tests with `yarn test` (Jest for JS, `uv run pytest` for Python)
- Typecheck and lint after each major task

## Common Development Patterns

### Data Hooks

Custom hooks like `useAnkiCards`, `useAnkiCharacters`, etc. handle:

- Loading states
- Error handling
- Data transformation
- Automatic retries

### Component Structure

- Props interfaces defined with TypeScript
- Context consumption via `useOutletContext<OutletContext>()`
- Settings access via `useSettings()` hook

### API Integration

- Chunked batch processing for large datasets
- Proper error handling and user feedback
- Progress tracking for long-running operations
- For anki queries, use this as a documentation https://docs.ankiweb.net/searching.html

## Methods

- Do not create git branches, everything goes to `main`.
- **Running git commands**: Read-only git commands (`git status`, `git diff`, `git log`, `git grep`) work inside the sandbox. Write and network git commands (`git add`, `git commit`, `git push`, `git pull`, `git fetch`, etc.) fail inside the sandbox because `.git/index.lock` creation and remote network access are blocked — run them directly with `BypassSandbox: true` instead of retrying.
