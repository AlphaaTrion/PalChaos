"""Run with Duffy_Lift.blend. Only export the Lucky accessory section."""
import bpy, math, random
from pathlib import Path
from mathutils import Vector
out=Path(__file__).resolve().parents[1]/'mod/DuffyBall/Scripts'
rng=random.Random(54)
scene=bpy.context.scene
bpy.data.objects['Side sweep'].hide_render=True
colors=['f01021','ff7706','ffed00','08b333','1657ff','980dba','ff101b']
mats=[]
for i,h in enumerate(colors):
    mat=bpy.data.materials.new('Lucky'+str(i))
    mat.use_nodes=True
    shader=mat.node_tree.nodes.get('Principled BSDF')
    shader.inputs[0].default_value=[(c/255)**2.2 for c in bytes.fromhex(h)]+[1]
    shader.inputs['Roughness'].default_value=.32 if i==6 else .86
    mats.append(mat)
for name in ('Crystal acetate','Satin titanium'):
    bpy.data.materials[name].node_tree.nodes.get('Principled BSDF').inputs[0].default_value=(.009,.009,.016,1)
verts=[]
indices=[]
def puff(center,scale,i,detail=2):
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=detail,radius=1)
    o=bpy.context.object
    o.name='Red nose' if i==6 else 'Curl'
    m=o.data
    m.materials.append(mats[i])
    for v in m.vertices:
        v.co=Vector(center)+Vector([a*b for a,b in zip(v.co,scale)])
    m.update()
    base=len(verts)
    for p in m.polygons:
        p.use_smooth=True
        indices.extend(base+j for j in p.vertices)
    for v in m.vertices:
        x,y,z=v.co
        a,b,c=v.normal
        verts.append(((-y-.00665)/.2356,x/.2356,(z-.0118)/.2356,-b,a,c,(i+.5)/8,.5))
for i in range(6):
    for row in range(5):
        t=(i+.5)*math.pi/6+rng.uniform(-.055,.055)
        y=-.060+row*.038
        r=1-.22*((row-2)/2)**2
        x=-.109*math.cos(t)*r
        if i in (0,5) and row==0:
            x*=1.27
            y+=.016
        z=.009+.134*math.sin(t)*r
        puff((x,y,z),(.043,.047,.043),i)
        for k in range(5):
            angle=k*math.tau/5
            dx=.024*math.sin(angle)
            puff((x+dx*math.sin(t)-.025*math.cos(t),y+.026*math.cos(angle),z+dx*math.cos(t)+.023*math.sin(t)),(.023,.024,.024),i,1)
puff((0,-.115,-.020),(.026,.026,.024),6,3)
with (out/'lucky.txt').open('w') as f:
    print('Rainbow.png',len(verts),len(indices),file=f)
    for v in verts: print(*('%.7g'%n for n in v),file=f)
    print(*indices,file=f)
def palette(name,p):
    im=bpy.data.images.new(name,width=256,height=32,alpha=False)
    im.pixels=[v for h in p for v in [*map(lambda c:c/255,bytes.fromhex(h)),1]*32]*32
    im.save(filepath=str(out/name))
palette('Rainbow.png',colors+['161620'])
palette('DarkFrames.png',['161620']*8)
scene.camera.data.ortho_scale=.363
scene.camera.location=(.16,-.95,.043)
scene.camera.rotation_euler=(Vector((0,0,.043))-scene.camera.location).to_track_quat('-Z','Y').to_euler()
scene.render.film_transparent=True
scene.render.resolution_x=scene.render.resolution_y=480
scene.render.resolution_percentage=100
scene.render.image_settings.color_mode='RGBA'
scene.cycles.samples=16
scene.render.filepath=str(out/'LuckyGDuffy.png')
bpy.ops.wm.save_as_mainfile(filepath=str(out.parents[2]/'LuckyGDuffy.blend'),copy=True)
bpy.ops.render.render(write_still=True)
