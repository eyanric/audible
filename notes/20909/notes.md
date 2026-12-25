# 20909 notes

- Dates: the raw date text is read by `parse_feed_date` (feeds.py); feedparser's `*_parsed`
  fields are never used (it drops AM/PM and zone and reads unknown zones as UTC).
- Certain zones: numeric offset, Z, UT/UTC/GMT, EST/EDT/CST/CDT/MST/MDT/PST/PDT. Everything
  else (EEST, BST, IST, military letters, no zone) is stored as unknown (NULL).
- `_news_start_failure` in server/app.py is a module-level side channel because
  `_build_news_poller` must keep returning a poller or None (tests patch it).
