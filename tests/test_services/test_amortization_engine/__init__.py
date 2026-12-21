"""
Tests for the amortization engine: the level-payment formula and the rate-history record.

*It graded the engine's forward projection of the contract too
(``project_forward``, its ``PeriodTerms`` feed and its ``ProjectionInputs``),
in a regression baseline on a $250,000.00 mortgage and in
``TestProjectForward``, until plan step recurrence:R16-f (ruling R-R53)
deleted the projection: the contract is the one replay with the contract's
cash, and those tests are re-cut onto it in ``test_the_contract_line_amortizes``.*
"""
