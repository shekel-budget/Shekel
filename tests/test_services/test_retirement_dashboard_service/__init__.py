"""
Shekel Budget App -- Retirement Dashboard Service Tests

Unit tests for the retirement dashboard's LOADER and RESOLVERS, and for the
figures the retirement picture publishes from them -- verifying that the gap
analysis and projection logic produce correct financial computations
independently of the Flask route layer.

Every seeded case goes through :func:`_picture`, which runs the ROUTE's own
sequence: load the render's inputs once, then derive the picture at a plan
point (plan step C2-f2d-2, which made that the ONE producer).  The figures
these cases assert on did not move -- only the surface they are read from.
"""
