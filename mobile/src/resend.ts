/* iOS closes an app's connections while it is in the background, so the first request after coming
   back can fail although the service is fine. Send it once more. Only for requests that are safe to
   repeat. An answer from the server, or running out of time, is final. */
export async function resendIfDropped<T>(send: () => Promise<T>, waitMs = 600): Promise<T> {
  try {
    return await send();
  } catch (e) {
    const { status, timedOut } = e as { status?: number; timedOut?: boolean };
    if (status !== 0 || timedOut) throw e;
    await new Promise((r) => setTimeout(r, waitMs));
    return send();
  }
}
