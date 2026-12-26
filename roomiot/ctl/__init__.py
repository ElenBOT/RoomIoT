"""8081-only IR-AC control backend (dry-run sender, rules, scheduler).

Never writes the production readings database. Store lives under
~/dev-frontend/data/ (or $CTL_DATA). GPIO / real IR is not enabled.
"""
__version__ = "0.1.0"
