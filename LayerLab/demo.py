from workspace import *
from psd_tools import PSDImage
def make_demo():
    doc=document(Image.open(SAMPLE),'房间静物')
    folder=RESULTS/'房间静物'
    folder.mkdir(parents=True,exist_ok=True)
    back=doc['layers'][0]
    for name,box,margin in [('花瓶与雏菊',[350,491,460,678],14),('台灯',[242,322,475,646],15),('猫摆件',[588,486,750,730],14)]:
        layer=segment(back['id'],box,name=name,source=doc['source'],covered=back.get('covered'))
        doc['layers'].insert(1,layer)
        back.update(repair(back['id'],layer,margin,track=True,covered=back.get('covered')))
        back['name']='修补背景'
        shutil.copyfile(path(layer['id']),folder/(name+'.png'))
        print(name, layer['w'], layer['h'], layer['method'],flush=True)
    # Manual cleanup strokes, only for the room study, replayable with the repair brush.
    background=photo(back['id']).original
    for line in [[(340,630),(438,632)],[(365,675),(534,677)]]:
        brush=Image.new('L',background.size)
        ImageDraw.Draw(brush).line(line,255,width=45)
        back["covered"]=coverage(brush,back.get("covered"))
        background=fill(background,brush,6)
    back['id']=store(background)
    shutil.copyfile(path(back['id']),folder/'修补背景.png')
    (folder/'房间静物.psd').write_bytes(export(doc))
    psd=PSDImage.open(folder/'房间静物.psd')
    print(psd.size,[(o.name,o.bbox,o.has_mask()) for o in psd])
    assert len(psd)==4 and psd.size==(1200,896)
    for item,o in zip(psd,doc['layers']):
        assert item.name==o['name'] and item.left==o['x'] and item.top==o['y']
        if not o['base']:
            assert item.has_mask()
            alpha=np.array(Image.open(path(o['id'])))[:,:,3]
            assert np.array_equal(np.asarray(item.mask.topil()),alpha)
    merged=psd.composite(force=True)
    merged.save(folder/'合成预览.png')
    print('MAE',np.abs(np.asarray(merged.convert('RGB'),float)-np.array(Image.open(SAMPLE).convert('RGB'))).mean())
    (RESULTS/'demo.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2))
if __name__=='__main__':make_demo()
