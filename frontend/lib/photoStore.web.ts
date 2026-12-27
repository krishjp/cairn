/** A browser may be shared, so photos waiting to be uploaded are only kept while the page is open. */

import type { Upload } from './photoQueue';

export const readQueue = (): Upload[] => [];
export const writeQueue = (_uploads: Upload[]) => {};
export const keepFile = (uri: string, _name: string) => uri;
export const fileUri = (uri: string) => uri;
export const dropFile = (_uri: string) => {};
export const formFile = async (uri: string): Promise<any> => (await fetch(uri)).blob();
