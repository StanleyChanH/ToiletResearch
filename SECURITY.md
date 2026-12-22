# Security policy

## Scope

Toilet Research is a local computation tool: a Python package, a command-line
program, and a single-file HTML page that runs in the browser without sending
anything over the network. There is no server, no database and no account
system.

The realistic security concerns are therefore:

- a malicious **scenario file or JSON input** passed to the CLI or the Python
  API (the project parses JSON and iterates over it; it does not execute it);
- a dangerously large **budget or period count** that makes a solve take very
  long (denial of service against your own machine);
- the **shareable link** of the demo, which stores the scenario in the URL
  fragment and decodes it on load. It is validated before use and never
  evaluated as code.

## Reporting

If you think you have found a vulnerability, please open a
[private security advisory](https://github.com/StanleyChanH/ToiletResearch/security/advisories/new)
or email the maintainer via the GitHub profile rather than opening a public
issue. Include the version, a minimal reproduction and the impact you expect.

## Supported versions

The latest released minor version receives fixes.
