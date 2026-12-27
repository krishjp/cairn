/** Desktop windows are wide enough for one broad column, with pictures to match. */
import { useWindowDimensions } from 'react-native';

export const WIDE_WINDOW = 900;

export const useIsWide = () => useWindowDimensions().width >= WIDE_WINDOW;

/**
 * How tall a picture or map is: as given on a phone, and on a wide window in proportion to
 * its width, without filling more than most of the window.
 */
export function useWideHeight(phone: number, boxWidth: number) {
  const { width, height } = useWindowDimensions();
  if (width < WIDE_WINDOW || !boxWidth) return phone;
  return Math.max(phone, Math.min(Math.round(boxWidth * 0.5), Math.round(height * 0.52)));
}
