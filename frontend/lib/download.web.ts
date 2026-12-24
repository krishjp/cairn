/** Hands a JSON document to the hiker: in a browser, as a file download. */
export async function saveJson(name: string, data: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  // Some browsers start the download after the click has returned
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
