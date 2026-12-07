"""Evenwhen.

Deliberately empty of re-exports. Import from the owning module: a barrel here
buys nothing this codebase uses, and costs the one thing it relies on — a sweep
that can tell live code from dead reads a re-export as a caller, so a package
root that names a symbol keeps it alive whether or not anything wants it.
"""
