# -*- coding: utf-8 -*-
"""XML from someone else: feeds, OPML files, documents.

One place says how it is parsed, so a parser default or an lxml upgrade cannot turn on external
entities (a `file://` entity reads a local file into the text) or the network. Feeds keep entities a
feed declares in its own DTD subset (`&nbsp;` defined inline: lxml 5+ resolves only those by default);
files people send (OPML, studio documents) resolve none and may have no DTD at all.
"""
from lxml import etree

XMLSyntaxError = etree.XMLSyntaxError


class HasDtd(ValueError):
    """A document that declares a DTD where none is allowed."""


def feed_parser():
    return etree.XMLParser(resolve_entities='internal', no_network=True, load_dtd=False, huge_tree=False)


def strict_parser():
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)


def feed(data):
    """A feed's root element (entities of its own inline DTD, nothing external)."""
    return etree.fromstring(data, parser=feed_parser())


def strict(data):
    """A user's file: no entity resolved, a DTD refused (HasDtd) whatever its encoding."""
    root = etree.fromstring(data, parser=strict_parser())
    docinfo = root.getroottree().docinfo
    if docinfo.doctype or docinfo.internalDTD is not None or docinfo.externalDTD is not None:
        raise HasDtd('a DTD')
    return root
