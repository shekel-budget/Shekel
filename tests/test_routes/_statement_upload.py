"""A statement file posted to an account the way its form posts it."""

from io import BytesIO


def upload_statement(client, account_id, payload, source="secu_checking_csv",
                     filename="statement.csv", **extra):
    """POST a statement file the way the form does."""
    data = {"source": source, **extra}
    if payload is not None:
        data["statement_file"] = (BytesIO(payload), filename)
    return client.post(
        f"/accounts/{account_id}/statements",
        data=data,
        content_type="multipart/form-data",
        follow_redirects=True,
    )
