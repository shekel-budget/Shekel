"""Migration ``3dc073ccf390``: the old Credit rows go on the card, and the CC Payback rows go.

step#1034's first migration (task#5583; ruling#5552, ruling#5573).  Its
refusals are :mod:`.test_the_refusals`'s, each planted and driven; what it
writes for each old shape, graded against the door that writes that shape
today, is :mod:`.test_the_conversion`'s; and the Spending report it puts right
(finding#5540) is :mod:`.test_the_spending_report`'s.
"""
