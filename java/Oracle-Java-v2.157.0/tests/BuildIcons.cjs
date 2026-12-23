// Render one vector master to the browser, Java and Windows sizes. No network.
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.join(__dirname, '..');
const folder = path.join(root, 'web', 'icons');
const svg = fs.readFileSync(path.join(folder, 'favicon.svg'), 'utf8');
const version = fs.readFileSync(path.join(root,'MANIFEST.MF'),'utf8').match(/^Implementation-Version: (\S+)/m)[1];

async function render(page, size, maskable=false, imageSource=svg) {
  const encoded = await page.evaluate(async ({svg,size,maskable}) => {
    const image = new Image();
    image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    const g = canvas.getContext('2d');
    if (maskable) {g.fillStyle='#030705';g.fillRect(0,0,size,size);}
    const pad = maskable ? Math.round(size * .115) : 0;
    g.drawImage(image, pad, pad, size-2*pad, size-2*pad);
    return canvas.toDataURL('image/png').split(',')[1];
  }, {svg:imageSource,size,maskable});
  return Buffer.from(encoded, 'base64');
}
function windowsIcon(images) {
  const table = Buffer.alloc(6 + 16*images.length);
  table.writeUInt16LE(1, 2);
  table.writeUInt16LE(images.length, 4);
  let offset = table.length;
  images.forEach(({size, png}, index) => {
    const p = 6 + 16*index;
    table[p] = table[p+1] = size === 256 ? 0 : size;
    table.writeUInt16LE(1,p+4);
    table.writeUInt16LE(32,p+6);
    table.writeUInt32LE(png.length,p+8);
    table.writeUInt32LE(offset,p+12);
    offset += png.length;
  });
  return Buffer.concat([table, ...images.map(item=>item.png)]);
}
(async () => {
  const browser = await chromium.launch({channel:process.env.ORACLE_BROWSER||'chrome', headless:true});
  try {
    const page = await browser.newPage();
    await page.route('**/*', route=>route.abort());
    const images=[];
    for (const size of [16,20,24,32,40,48,64,96,128,256]) images.push({size,png:await render(page,size)});
    fs.writeFileSync(path.join(root,'Oracle-v'+version+'.ico'), windowsIcon(images));
    for (const [name,size] of Object.entries({'icon-192':192,'icon-512':512,'icon-maskable-512':512,
          'apple-touch-icon':180,'favicon-32':32,'tray':64,'tray-light':64})) {
      const png=await render(page,size,name.includes('maskable'));
      fs.writeFileSync(path.join(folder,name+'.png'),png);
    }
    // The same bare ring is used in the Swing and web chat headers.
    const symbol = svg.replace(/<rect x="\.5"[^>]+\/>/, '');
    if (symbol===svg) throw new Error('The tile is missing in the master SVG.');
    fs.writeFileSync(path.join(folder,'mark-192.png'),await render(page,192,false,symbol));
    console.log('Oracle '+version+' icon set rendered at '+images.length+' Windows sizes and 8 shared images.');
  } finally {await browser.close();}
})().catch(err => { console.error(err); process.exitCode = 1; });
