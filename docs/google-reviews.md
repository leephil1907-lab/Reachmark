# Real Google reviews on the public site

The site shows Reachmark Digital's real Google rating and up to five real Google
reviews on `/reviews` and in the home page's **Client words** card. It reads them
server-side from **Places API (New)**. No review, rating or reviewer is invented,
and the API key is never sent to a browser.

Google exposes at most five reviews per place through Places API. The page says
so and links to the complete list on Google.

## What you need

1. A Google Cloud project with **billing enabled**.
2. **Places API (New)** enabled for that project.
3. A server-side API key restricted to **Places API (New)**.
   - Do **not** reuse a browser/maps JavaScript key here.
   - An HTTP-referrer restriction will reject server-side calls. Use an API
     restriction, or no application restriction plus a tight API restriction.
4. The **Place ID** for Reachmark Digital's Google Business Profile.

## Configure

Set these in the hosting environment (Railway) and redeploy/restart:

```text
GOOGLE_PLACES_API_KEY=<server-side key>
GOOGLE_PLACE_ID=<place id>
```

The existing `GOOGLE_PLACES_API_KEY` used by the Scout and map finder is the
same key. If it is already set, you only need `GOOGLE_PLACE_ID`.

### Find the Place ID

With the key available locally:

```bash
GOOGLE_PLACES_API_KEY='...' python -m web.google_places_reviews --resolve "Reachmark Digital, Lagos"
```

Pick the matching row and set `GOOGLE_PLACE_ID` to its ID. The command prints no
secrets.

## Verify

1. Restart the app.
2. Open `/reviews`. A dark **Google reviews** panel should show the real
   aggregate rating, the real review count and all reviews Google returned.
3. Open `/` and check the **Client words** card. The newest reviews from Google
   and from the on-site review form are merged, with each Google card labelled
   and linked.
4. If the key or Place ID is missing, or Google is unavailable, the page keeps
   the existing Google profile links instead of showing a blank or fake panel.

## Behaviour and limits

- **Live fetch, no storage.** Each page view makes one Place Details call and
  the review content is not written to SQLite. Google's current Places policy
  does not allow caching or storing review content; not storing reviewer names
  or avatars is also the safer privacy default. The trade-off is one billed call
  per page view. If traffic grows, move this panel to the Business Profile API
  or a Google review widget rather than adding a cache.
- **Failure fallback:** if Google is unavailable or rejects the key, the page
  keeps the existing profile links. Nothing is invented to fill a gap.
- **No cherry-picking:** reviews are rendered in Google's relevance order,
  including low ratings.
- **Author attribution:** every Google review shows the reviewer's avatar, name
  and profile link where Google supplies them, plus a link to the individual
  review on Google.
- **Google Maps attribution:** the panel shows the text **Google Maps** in
  Roboto/body font at 12px, with `translate="no"`, and links to the profile.
- **Review policy notice:** a short note explains that Google checks for and
  removes fake reviews and links to Google's policy.
- **No API key in HTML:** the key is only in the outbound request header.
- **Tests never call Google:** `tests/test_google_places_reviews.py` patches the
  HTTP call.
- **Not legal advice:** confirm the current attribution and caching terms for
  your Google Cloud account before launch.
