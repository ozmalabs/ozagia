# `ozagia-recipe`

> **Generated file.** Built by `scripts/docs/generate_docs.py` from `src/ozagia/deepseek_recipe/__main__.py` (ozagia `0.1.5.dev0`). Do not edit by hand: change the source code and regenerate.

Source: `src/ozagia/deepseek_recipe/__main__.py` (`ozagia-recipe` entry point).

# `ozagia-recipe`

Convert DeepSeek API requests and render V4/V4.1 prompts.

```
usage: ozagia-recipe [-h] {render,convert} ...
```

## `ozagia-recipe render`

```
usage: python -m ozagia.deepseek_recipe render [-h] [--request REQUEST]
                                               [--protocol {auto,chat,messages,responses}]
                                               [--model-version {v4,v41}]
                                               [--prompt-only]
```

| option | type | values | default | help |
|---|---|---|---|---|
| `--request`, `-r` |  |  | `-` | request JSON file, or - for stdin |
| `--protocol` |  |  | `auto` | — |
| `--model-version` |  |  |  | override the model version mapping |
| `--prompt-only` |  |  |  | print only the raw prompt string |

## `ozagia-recipe convert`

```
usage: python -m ozagia.deepseek_recipe convert [-h] [--request REQUEST]
                                                [--protocol {auto,chat,messages,responses}]
                                                [--model-version {v4,v41}]
```

| option | type | values | default | help |
|---|---|---|---|---|
| `--request`, `-r` |  |  | `-` | request JSON file, or - for stdin |
| `--protocol` |  |  | `auto` | — |
| `--model-version` |  |  |  | override the model version mapping |
