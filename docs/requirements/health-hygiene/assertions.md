# Changed assertions (owner rule 670)

None. HG-1 now keeps a restart in attention unless its age is proven by boot-session identity and monotonic time, so the two
earlier pins (test_cli_status_client_boundary `test_H1c_4_6_...`, test_collector_exit `test_E1_...`: a restart whose age is
unproven shows in `account_health.attention`) hold unchanged; both files are back at their original text.
`account_health.info` and `.summary` are additive fields. The HG-6 positive tests of this unit (own tests, added earlier)
now carry cleanup proof; the case without it expects the refusal `reservation_open`.
