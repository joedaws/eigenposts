# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [Unreleased]

### Added
- Rename 'public' field to 'indexable' in insight lexicon and codebase (#1)

### Fixed

### Changed
- update the eigenposts script to be able to load all markdown files from a directory. For example, my zk cli directory for daily freewrites (#10)
- load_corpus directory support (#12)
- Improve CLAUDE.md with instructions specific to the eigenposts project (#7)
- update the root insight data structures and atproto lexicons to reflect the readme section What happens during a run (#3)
- update the python scripts and abstractions to reflect the desired run path in the README section what happens during a run (#4)
- update the root insight data structures and atproto lexicons to reflect the readme section What happens during a run (#3)
- decide if the lexicon files should be along side the python module eigneposts? I think yes (#6)
- add a .gitignore that is appropriate for a python and atproto project (#5)
- enforce that rootRevision putRecords include a note about the change, it should not be optional (#2)
