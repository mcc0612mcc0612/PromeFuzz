  Summary of PLAN.md updates

  - Clarified scope: Do not modify preprocess. Assume custom_api.json already exists next to
  api.json.
  - Generate change: Add a boolean flag --use-custom-api to cli/generate.py.
  - Behavior:
      - Default: unchanged, use api.json/pkl from preprocess.
      - With --use-custom-api: load custom_api.json; only those APIs are used for generation. If
  the file is missing, show a clear error.
  - Workflow:
      - Run preprocess and comprehend as usual.
      - Run generate with --use-custom-api to limit to custom_api.json.

  Confirm and I’ll implement:

  - Add --use-custom-api to cli/generate.py.
  - Load database/<lib>/output/preprocessor/custom_api.json.
  - Filter the API set accordingly before generation.
  - Keep all existing defaults and paths intact.