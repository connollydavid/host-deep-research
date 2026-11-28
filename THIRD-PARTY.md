# Third-party notices

## hffmnnj.deep-research

- Source: https://github.com/hffmnnj/opencode-deep-research
- Pin: `d977301`
- License: MIT
- Notice: `resources/arms/hffmnnj/LICENSE`
- Use: the bundled `hffmnnj` arm; embedding mode off.

The plugin's source, content and assets are vendored unmodified under
`resources/arms/hffmnnj/` except for the removal of `.git`, `.github`, `test`
and `docs` from the snapshot. The MIT notice is retained.

## OpenCode

- Source: https://github.com/anomalyco/opencode/releases/tag/v2.4.2
- Release: v2.4.2
- Archive sha256: `452912288f934d1771bd5bd0d8611ba3a6adc3db3ac3333c37facf373770ba66`
- Binary sha256: `523b1502d1d556998b0904235cef65eb1d8cf8362b4e2faa7ae7a170c9a44cd4`
- License: MIT
- Use: external prerequisite; the binary is not redistributed by this
  component. The shim refuses another digest.

## SimpleQA

- Source: https://openaipublic.blob.core.windows.net/simple-evals/simple_qa_test_set.csv
- Dataset sha256: `feee3f7e7db3617e94e8fcf1977b756ec420ef8568f4e0fcbbe0e92e9d5fc032`
- License: MIT
- Use: fetched at run time for known-answer tasks; never redistributed.

## Excluded

`gptr-mcp` is not bundled. It has no license at its pin and is an MCP server,
not a deep-research arm.
