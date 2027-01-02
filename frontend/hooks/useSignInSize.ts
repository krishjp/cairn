import { useWindowDimensions } from 'react-native';
import { HEADING_SCALE, SIGN_IN_BUTTON } from '../constants/Layout';

/**
 * The size of the buttons that sign you in, which grow whole with the phone's text size: Apple and Google
 * each fix how large the words and logo are next to the button. Their words must not scale by themselves.
 */
export function useSignInSize() {
  const { fontScale } = useWindowDimensions();
  const scale = Math.min(Math.max(fontScale, 1), HEADING_SCALE);
  return { scale, height: SIGN_IN_BUTTON.height * scale, fontSize: SIGN_IN_BUTTON.fontSize * scale };
}
