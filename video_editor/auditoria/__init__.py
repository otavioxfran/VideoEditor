"""Full audit of a finished video (`cli.py auditar`): only reports, never edits.

Checks the final MP4 the way the manual audit did (frames, joins, final speech, on-screen text,
mirrored text, removed speech) and writes one Markdown report. Cuts and fact-checking stay with
the human (or Claude) reading it.
"""
