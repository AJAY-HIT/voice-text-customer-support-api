# Contributing to Relay

Start with the [setup instructions](README.md). Reproduce your change locally and describe the behavior someone else can verify.

## First check

Try a billing complaint in demo mode. An unavailable speech service should leave the text reply intact.

Use generated audio and mocked cloud calls. Never upload customer recordings, transcripts or provider keys.

## Submit a change

1. Search the open issues. If a problem is new, include a minimal reproduction and the result you expected.
2. Work on a branch from main. Keep the change focused and add a regression test for a bug fix.
3. Run `python -m unittest discover -s tests -v` from the repository root. Include any manual checks for behavior the tests do not cover.
4. Open a pull request describing the user impact and any limitations. Update the README for changed behavior.

Use the [security policy](SECURITY.md) for sensitive reports. Contributions are accepted under the [MIT license](LICENSE).
