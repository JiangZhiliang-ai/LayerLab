from workspace import *
d=json.loads((RESULTS/'demo.json').read_text())
bg=photo(d['layers'][0]['id']).original
for i,coords in enumerate([[(388,667),(490,681)],[(322,622),(411,628)],[(678,711),(708,717)]]):
    q=Image.new('L',bg.size)
    ImageDraw.Draw(q).line(coords,255,width=28)
    bg=fill(bg,q,6)
bg.save(RESULTS/'clean.png')
