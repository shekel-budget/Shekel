"""Every merchant this account has seen, and what the owner said about each.

Plan step **bank_import:X-gk**, ruling **bank_import:R-IC**.  The DURABLE home
for a standing answer: one row per merchant, whether or not a line is waiting
and whether or not anybody has answered.

``TestTheMerchantsNoOtherSurfaceShows`` **is the defect this step closes**, and
it is the one assertion nothing else in this package can make: the queue's
control, the register's control and the receipt's offer are each PARTIAL, and
there are merchants no union of the three renders at all.  Measured 2026-08-31 on a
migrated clone of the developer's own database, account 1: **62 merchants, 30
answered and 32 not**, the queue rendering 0 rows and the register 30 -- so 32
merchants had nowhere to be answered for.  The case reproduces that shape on a
fixture rather than citing it.

Every refusal and every bound below is a FIRING CONTROL, written to fail if
the thing it grades were deleted.
"""
