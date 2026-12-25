import { english } from "../lib/pageText";

export const ANDROID_GUIDE_URL = "https://github.com/umutkeltek/healthsave-observatory/blob/main/docs/capture/android-health-connect.md";

// Each line repeats what that phone's app says itself: the iPhone app sends the last
// 7 days without Pro, the Android app sends nothing to a server without Pro.
export function PhoneWays({ tr = english }: { tr?: typeof english }) {
  return (
    <ul className="phone-ways">
      <li>
        <b>{tr("iPhone")}</b>
        {tr("Without Pro, you can send the last 7 days for free. Your whole history and automatic sync need Pro.")}
      </li>
      <li>
        <b>{tr("Android")}</b>
        {tr("Setup and the connection test are free. Sending to a server needs Pro and an https:// address.")}{" "}
        <a href={ANDROID_GUIDE_URL} target="_blank" rel="noreferrer">{tr("Android guide ↗")}</a>
      </li>
    </ul>
  );
}
