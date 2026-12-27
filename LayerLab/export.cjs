// Each layer has independent pixels, position and a Photoshop user mask.
const {createCanvas,loadImage}=require('@napi-rs/canvas');
const ag=require('ag-psd'),fs=require('node:fs');
ag.initializeCanvas(createCanvas);
async function write(doc){
  const {width,height}=doc;
  const canvas=createCanvas(width,height),ctx=canvas.getContext('2d');
  const children=[];
  // LayerLab stores bottom first. ag-psd writes the first element at the bottom.
  for(const layer of doc.layers){
    const {x:left,y:top,name,hidden}=layer;
    const img=await loadImage(fs.readFileSync(layer.file));
    const c=createCanvas(img.width,img.height),g=c.getContext('2d');
    g.drawImage(img,0,0);
    if(!hidden)ctx.drawImage(c,left,top);
    const item={name,hidden,left,top,canvas:c};
    if(!layer.base){
      const mask=createCanvas(img.width,img.height),m=mask.getContext('2d');
      const d=g.getImageData(0,0,c.width,c.height),a=m.createImageData(c.width,c.height);
      for(let i=0;i<d.data.length;i+=4){
        a.data[i]=a.data[i+1]=a.data[i+2]=d.data[i+3];
        a.data[i+3]=255; d.data[i+3]=255;
      }
      g.putImageData(d,0,0);m.putImageData(a,0,0);
      item.mask={canvas:mask,top,left,defaultColor:0,positionRelativeToLayer:false};
    }
    children.push(item);
  }
  const buf=ag.writePsdBuffer({width,height,canvas,children},{noBackground:true,trimImageData:false});
  process.stdout.write(buf);
}
write(JSON.parse(fs.readFileSync(0,'utf8'))).catch(e=>{console.error(e);process.exitCode=1});
