"""Every submitted ``*_id`` field reads one spelling of one id.

Plan step X-ae / finding N-141.  ``marshmallow.fields.Integer`` is crash-safe
-- it catches the ``ValueError`` -- but it is as lax as ``int()`` about what it
will read, so before :class:`~app.schemas.validation._helpers.RowId` the row-id
declarations in ``app/schemas/validation`` accepted seven spellings of "the row
I mean", two of which name no row at all.  **74 declarations now use ``RowId``**
(75 until plan step X-f1c3c deleted ``AnchorUpdateSchema.version_id`` with the
optimistic lock that read it -- ruling R-EN)
-- 73 named ``*_id`` plus the two ``recurrence_pattern`` fields, which are
``ref.recurrence_patterns`` primary keys under a name the first version of the
gate in ``test_no_id_field_was_missed.py`` could not see.

That gate's completeness arm is the one that matters most: it is what stops
the 76th declaration from being written with the lax field.
"""
