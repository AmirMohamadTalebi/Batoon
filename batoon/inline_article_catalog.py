"""Literal local search of developer-owned Telegram inline article cards."""

from dataclasses import dataclass, field
from typing import NoReturn, Self

from .inline_article import InlineArticle, _plain_text

_MAX_ARTICLES = 256
_MAX_KEYWORDS = 16
_MAX_TOTAL_BYTES = 512 * 1024
_MAX_QUERY_CHARS = 256
_MAX_RESULTS = 50


@dataclass(frozen=True, slots=True, init=False)
class InlineArticleSearchPage:
    """Immutable local matching cards, total count and next matching offset.

    Contains the original native article objects, in registration order.
    The optional offset is a numeric local list position, not a provider
    request parameter or continuation credential.
    """

    articles: tuple[InlineArticle, ...] = field(repr=False)
    total_matches: int
    next_offset: int | None

    def __init__(self) -> None:
        raise TypeError("Use InlineArticleCatalog.search_page to obtain a page.")

    @classmethod
    def _create(
        cls, articles: tuple[InlineArticle, ...], total_matches: int, next_offset: int | None,
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "articles", articles)
        object.__setattr__(result, "total_matches", total_matches)
        object.__setattr__(result, "next_offset", next_offset)
        return result

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Inline article search pages cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Inline article search pages cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class InlineArticleCatalog:
    """Immutable ordered developer-owned article choices and explicit search aliases.

    Accept a plain list or tuple containing 0–256 native InlineArticle
    objects, with distinct exact IDs. Optional keywords map known exact
    article IDs to plain tuples of 0–16 nonblank literal aliases, each
    at most 128 characters. All article ID, title, body and alias text
    together must fit 512 KiB UTF-8. The original article objects are
    retained, not rebuilt or altered; mutable configuration containers
    are not retained.

    Search uses only title and explicit aliases, never article bodies.
    This local catalog does not answer an inline query, make any provider
    request, infer language, authorize results or perform a send.
    """

    _entries: tuple[tuple[InlineArticle, tuple[str, ...]], ...] = field(repr=False)

    def __init__(
        self, articles: list[InlineArticle] | tuple[InlineArticle, ...], *,
        keywords: dict[str, tuple[str, ...]] | None = None,
    ) -> None:
        if hasattr(self, "_entries"):
            raise TypeError("InlineArticleCatalog cannot be initialized more than once.")
        if type(articles) is not list and type(articles) is not tuple:
            raise TypeError("Inline article catalog requires a plain list or tuple.")
        if len(articles) > _MAX_ARTICLES:
            raise ValueError("Inline article catalog accepts at most 256 articles.")
        snapshot = tuple(articles[:_MAX_ARTICLES + 1])
        if len(snapshot) > _MAX_ARTICLES:
            raise ValueError("Inline article catalog accepts at most 256 articles.")

        known: set[str] = set()
        total = 0
        for article in snapshot:
            if type(article) is not InlineArticle:
                raise TypeError("Inline article catalog requires native InlineArticle objects.")
            InlineArticle._snapshot(article)
            if article.id in known:
                raise ValueError("Inline article catalog IDs must be unique.")
            known.add(article.id)
            total += sum(len(text.encode("utf-8")) for text in (article.id, article.title, article.text))
            if total > _MAX_TOTAL_BYTES:
                raise ValueError("Inline article catalog exceeds its total UTF-8 size limit.")

        aliases: dict[str, tuple[str, ...]] = {}
        if keywords is not None:
            if type(keywords) is not dict:
                raise TypeError("Inline article catalog keywords must be a plain dictionary.")
            if len(keywords) > len(snapshot):
                raise ValueError("Inline article catalog keywords must identify configured articles.")
            for key, terms in keywords.items():
                _plain_text(key, "Inline article catalog keyword ID", 64, max_bytes=64)
                if key not in known:
                    raise ValueError("Inline article catalog keywords must identify configured articles.")
                if type(terms) is not tuple:
                    raise TypeError("Inline article catalog aliases must be plain tuples.")
                if len(terms) > _MAX_KEYWORDS:
                    raise ValueError("Inline article catalog accepts at most 16 aliases per article.")
                normalized: list[str] = []
                for term in terms:
                    alias = _plain_text(term, "Inline article catalog alias", 128)
                    total += len(alias.encode("utf-8"))
                    if total > _MAX_TOTAL_BYTES:
                        raise ValueError("Inline article catalog exceeds its total UTF-8 size limit.")
                    normalized.append(alias.casefold())
                aliases[key] = tuple(normalized)

        object.__setattr__(self, "_entries", tuple(
            (article, (article.title.casefold(), *aliases.get(article.id, ())))
            for article in snapshot
        ))

    def search(self, query: str, *, limit: int = _MAX_RESULTS) -> tuple[InlineArticle, ...]:
        """Return up to limit matching articles, in original registration order.

        Apply Unicode casefold to the literal query and split on Unicode
        whitespace. Every term must occur as a substring of the casefolded
        title or one explicit alias, possibly in different fields. There is
        no fuzzy matching, accent/letter normalization, token-boundary
        interpretation, body search or ranking. An empty/whitespace-only
        query returns the first items in registration order. Query must be
        plain valid UTF-8 text of at most 256 characters; limit is a plain
        integer in 1..50. Returned objects are the native configured cards;
        no provider validation or automatic answer/send is performed.
        """
        if type(limit) is not int:
            raise TypeError("Inline article catalog limit must be a plain integer.")
        if not 1 <= limit <= _MAX_RESULTS:
            raise ValueError("Inline article catalog limit must be between 1 and 50.")
        if type(query) is not str:
            raise TypeError("Inline article catalog query must be a plain string.")
        if len(query) > _MAX_QUERY_CHARS:
            raise ValueError("Inline article catalog query exceeds 256 characters.")
        try:
            query.encode("utf-8")
        except UnicodeError:
            raise ValueError("Inline article catalog query must be valid UTF-8 text.") from None

        terms = query.casefold().split()
        matches: list[InlineArticle] = []
        if type(self) is not InlineArticleCatalog:
            # Preserve the inherited lookup/evaluation path for subclasses.
            for article, fields in self._entries:
                if all(any(term in value for value in fields) for term in terms):
                    matches.append(article)
                    if len(matches) == limit:
                        break
            return tuple(matches)
        # The native configuration contains only plain strings and tuples.
        # Short-circuit in the original term/field order without creating a
        # generator per article and term. Empty terms match every article.
        for article, fields in self._entries:
            for term in terms:
                for value in fields:
                    if term in value:
                        break
                else:
                    break
            else:
                matches.append(article)
                if len(matches) == limit:
                    break
        return tuple(matches)

    def search_page(
        self, query: str, *, offset: int = 0, limit: int = _MAX_RESULTS,
    ) -> "InlineArticleSearchPage":
        """Return one local page and the exact total count of matching cards.

        The plain integer offset (0..256) counts **matches**, not source
        registration indices. Limit is a plain integer in 1..50; a page
        past the end is empty and has no next offset. Query validation and
        literal matching use search() semantics. Match counts describe only
        this immutable local catalog; no provider cursor, answer, account,
        authorization, tracking, state or network operation occurs.
        """
        if type(self) is not InlineArticleCatalog:
            raise TypeError("Inline article search pages require a native catalog.")
        if type(offset) is not int:
            raise TypeError("Inline article search page offset must be a plain integer.")
        if not 0 <= offset <= _MAX_ARTICLES:
            raise ValueError("Inline article search page offset must be between 0 and 256.")
        if type(limit) is not int:
            raise TypeError("Inline article catalog limit must be a plain integer.")
        if not 1 <= limit <= _MAX_RESULTS:
            raise ValueError("Inline article catalog limit must be between 1 and 50.")
        # Let the unchanged native public search validate and match through
        # its first fifty results. If the result is shorter, it is complete.
        matches = InlineArticleCatalog.search(self, query, limit=_MAX_RESULTS)
        if len(matches) == _MAX_RESULTS:
            # IDs are distinct in the immutable native catalog, so the last
            # returned article has a unique identity in the original sequence.
            # Advance to it by identity, without repeating any prior matching.
            last = matches[-1]
            remaining = iter(self._entries)
            for article, _ in remaining:
                if article is last:
                    break
            else:
                raise RuntimeError("Inline article catalog returned an inconsistent search match.")
            terms = query.casefold().split()
            complete = list(matches)
            for article, fields in remaining:
                if all(any(term in value for value in fields) for term in terms):
                    complete.append(article)
            matches = tuple(complete)
        total_matches = len(matches)
        end = offset + limit
        return InlineArticleSearchPage._create(
            matches[offset:end], total_matches, end if end < total_matches else None,
        )

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Inline article catalogs cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Inline article catalogs cannot be restored.")
