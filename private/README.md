# private/: book-specific plugins

Sportsbook-specific adapters (endpoints, headers, ID mappings, parsing) go here as `private/<module>.py`, each with
a class implementing `bk_lab.books.base.SportsbookAdapter`. Enable one by name in `config/lab.toml`:

```toml
[books.my_book]
adapter = "private.my_module:MyBookAdapter"
book = "somebook"
```

Core code never imports these modules; `bk_lab.books.loader` loads them by config name. This directory is gitignored (except this README), so book-specific code stays local. Nothing in this repo may log in,
use cookies or credentials, or touch a bet slip or account; see CONTRIBUTING.md.
