/** A browser keeps pictures itself. */
export const keptPhoto = (address: string): string | null => address;
export const keepPhoto = (address: string): Promise<string> => Promise.resolve(address);
