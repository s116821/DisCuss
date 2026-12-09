# Verification

The offline regression test accepts a synthetic frame from a member with a server display name, removes the member before recognition, then flushes the delayed digest with an unavailable publisher-side name. The first send fails and the second succeeds. Both attempts must use the same escaped name and clear the pending excerpt after acknowledgment. Before the implementation this test published “Unknown member”.

The capture name follows the same buffer, chunk and pending instance as the quote. The pending byte calculation includes its UTF-8 bytes. Statistics writes still use the member ID. Existing feed tests cover expiry, opt-out, deletion, delivery retries and bounded queues.
