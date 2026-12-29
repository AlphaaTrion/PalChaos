import bpy as b,numpy as np
from pathlib import Path
from mathutils import Vector
src=Path(__file__).resolve().parent
out=src/'portraits'
out.mkdir(exist_ok=True)
for file in sorted((src.parent/'viewer_models').rglob('*.blend')):
 if 'UNRIGGED' in file.name:continue
 b.ops.wm.open_mainfile(filepath=str(file),load_ui=False)
 s=b.context.scene
 cam=s.camera
 s.render.engine='CYCLES'
 s.cycles.samples=10
 s.cycles.use_denoising=True
 s.render.film_transparent=True
 s.render.image_settings.file_format='PNG'
 s.render.image_settings.color_mode='RGBA'
 s.render.resolution_x=s.render.resolution_y=256
 s.render.resolution_percentage=100
 cam.data.type='ORTHO'
 b.context.view_layer.update()
 deps=b.context.evaluated_depsgraph_get()
 pts=[]
 for o in s.objects:
  if o.type!='MESH' or o.hide_render:continue
  if len(o.data.vertices)<=4 and max(o.dimensions)>20:o.hide_render=True;continue
  obj=o.evaluated_get(deps)
  mat=cam.matrix_world.inverted()@obj.matrix_world
  pts.extend(tuple(mat@v.co) for v in obj.data.vertices)
 a=np.array(pts)[:,:2]
 x,y=(a.max(0)+a.min(0))/2
 cam.location+=cam.matrix_world.to_3x3()@Vector((x,y,0))
 cam.data.ortho_scale=max(np.ptp(a,axis=0))*1.055
 s.render.filepath=str(out/(file.stem.split('_')[0]+'.png'))
 b.ops.render.render(write_still=True)
