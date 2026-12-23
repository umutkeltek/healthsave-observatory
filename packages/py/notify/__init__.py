"""Messages from the person's own server: a weekly note, a reminder when the
phone stops sending, and a line when a habit test changes sides.

``record``, ``weekly_note``, ``reminders``, ``habit`` and ``schedule`` are pure:
values in, text or times out. ``channels`` is the only module that sends, and
``service`` joins them with storage.
"""
