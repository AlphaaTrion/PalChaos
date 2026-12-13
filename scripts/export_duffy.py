"""Run in factory-startup Blender with Duffy_Lift.blend open."""
import bpy
from pathlib import Path
from mathutils import Vector
out = Path(__file__).resolve().parents[1]/'mod/DuffyBall/Scripts'
out.mkdir(parents=True,exist_ok=True)
objects = [o for o in bpy.context.scene.objects if o.type=='MESH']
for o in objects:
    if o.name=='Side sweep':
        src=o.data
        assert len(src.vertices)==880*66 and tuple(src.polygons[63].vertices)==(66,67,70,69)
        faces=[]
        tex=[]
        for strand in range(880):
            rings=[strand*66+i*3 for i in (0,5,10,16,21)]
            for a,b in zip(rings,rings[1:]):
                for j in range(3):
                    k=(j+1)%3
                    faces.append((a+j,a+k,b+k,b+j))
                    u=src.uv_layers.active.data
                    i=(strand*63+a%66+j)*4
                    t=(strand*63+b%66-3+j)*4
                    tex.extend([u[l].uv[:] for l in (i,i+1,t+2,t+3)])
        ids=sorted(set(v for face in faces for v in face))
        remap={v:i for i,v in enumerate(ids)}
        hair=bpy.data.meshes.new('Sweep LOD')
        hair.from_pydata([src.vertices[v].co[:] for v in ids],[],[tuple(remap[v] for v in f) for f in faces])
        hair.materials.append(src.materials[0])
        uv=hair.uv_layers.new()
        for loop,p in zip(uv.data,tex): loop.uv=p
        hair.update()
        o.data=hair
        continue
    mod=o.modifiers.new('Game LOD','DECIMATE')
    mod.ratio=0.054 if o.name=='Portrait' else 0.024 if o.name=='Side sweep' else 0.32
deps=bpy.context.evaluated_depsgraph_get()
sections={}
for o in objects:
    obj=o.evaluated_get(deps)
    m=obj.data
    m.calc_loop_triangles()
    for tri in m.loop_triangles:
        mat=m.materials[tri.material_index]
        keys,idx=sections.setdefault(mat.name,({},[]))
        for i in tri.loops:
            v=m.vertices[m.loops[i].vertex_index]
            x,y,z=obj.matrix_world@v.co
            nx,ny,nz=obj.matrix_world.to_3x3()@v.normal
            u,w=m.uv_layers.active.data[i].uv if m.uv_layers.active else (.5,.5)
            key=(-y,x,z,-ny,nx,nz,u,1-w)
            idx.append(keys.setdefault(key,len(keys)))
points=[Vector(k[:3]) for keys,_ in sections.values() for k in keys]
lo,hi=[Vector([fn(p[i] for p in points) for i in range(3)]) for fn in (min,max)]
center=(lo+hi)/2
with (out/'mesh.txt').open('w') as f:
    for name,(keys,idx) in sections.items():
        mat=bpy.data.materials[name]
        img=next((n.image for n in mat.node_tree.nodes if n.type=='TEX_IMAGE'),None)
        if not img:
            img=bpy.data.images.new(name,4,4)
            img.generated_color=mat.node_tree.nodes.get('Principled BSDF').inputs[0].default_value
        filename=name.replace(' ','_')+'.png'
        img.save(filepath=str(out/filename))
        print(filename,len(keys),len(idx)//3)
        print(filename,len(keys),len(idx),file=f)
        for k in keys:
            p=(Vector(k[:3])-center)/(hi.z-lo.z)
            print(*('%.7g'%n for n in (*p,*k[3:])),file=f)
        print(*idx,file=f)
bpy.ops.wm.save_as_mainfile(filepath=str(out.parents[2]/'DuffyBall_LOD.blend'),copy=True)
