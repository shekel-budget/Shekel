"""A bank line that is money moving between two of the owner's accounts: the TRANSFER door.

step#5047, task#5268.  The door (``statement_match._transfer``) makes the
one-time transfer the books lack at the bank's amount and day, settles it with
the line's side observed and the other side borrowing that day, and matches
the line to it, recording the transfer as what the act made.  These cases
grade what it writes, every refusal it owes before its first write, and its
arm in the reviewed pass.
"""
