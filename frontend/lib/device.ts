import { Platform } from 'react-native';

export const IS_IPAD = Platform.OS === 'ios' && Platform.isPad;

/** What to call the thing the app runs on, as in "saved on this iPhone" */
export const DEVICE = IS_IPAD ? 'iPad' : Platform.OS === 'ios' ? 'iPhone' : 'phone';
