// Photos in messages, the rules without the page (ui/composer.js, ui/photoview.js): tested in tests/web/photoview.test.mjs.

/** The file name a saved photo gets: the type comes from the data: URL itself. */
export function photoName(src, n) {
  const kind = /^data:image\/(png|jpeg|gif|webp);/.exec(src || '')?.[1] || 'png';
  return `Oracle photo ${n}.${kind === 'jpeg' ? 'jpg' : kind}`;
}

/** Only pictures that are in the message itself are shown: nothing is ever fetched from an address. */
export const photosOf = (images) => (Array.isArray(images) ? images : []).filter((s) => typeof s === 'string' && s.startsWith('data:image/'));

/** Pictures browsers can't show. Windows often gives them no type, so the name counts too. */
const HELP_EXT = /\.(heic|heif|hif|tiff?)$/i;
const HELP_TYPE = /^image\/(heic|heif|tiff)/i;
const str = (v) => (typeof v === 'string' ? v : '');

/** The file window's filter. */
export const ACCEPT = 'image/png,image/jpeg,image/webp,image/gif,image/heic,image/heif,image/tiff,image/avif,image/bmp,.heic,.heif,.hif,.tif,.tiff,.avif,.bmp';

/** Is this picture one Oracle has to turn into a JPEG first (POST /api/pictures)? */
export const needsHelp = (f) => HELP_TYPE.test(str(f?.type)) || (!str(f?.type) && HELP_EXT.test(str(f?.name)));

/** A picture for the message, rather than a file for a project? */
export const isImage = (f) => str(f?.type).startsWith('image/') || needsHelp(f);
