"""Access to Common Crawl's archive: path lists, the URL index and WARC records.

Everything is read from ``https://data.commoncrawl.org/`` with HTTP range requests through
``client.CommonCrawlClient``; no request is sent to the crawled sites (``docs/commoncrawl.md``).
"""
