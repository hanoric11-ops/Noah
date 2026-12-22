#!/usr/bin/env python3
"""Build Noah's original, offline Aurora GLB from procedural surfaces.

Reference: assets/aurora/companion.png.  No source image is embedded in the model.
Run from any directory with Python 3; the output is deterministic.
"""
import argparse
import json
import math as m
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'noah/ui/web3d/models/aurora-companion.glb'
TAU = m.tau


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def unit(v):
    length = m.sqrt(sum(a*a for a in v)) or 1
    return tuple(a/length for a in v)


def signed_power(x, p):
    return m.copysign(abs(x)**p, x)


def color(hex_rgb):
    rgb = [int(hex_rgb[i:i+2], 16)/255 for i in (0, 2, 4)]
    return [c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4 for c in rgb]


class GLB:
    def __init__(self):
        self.data = bytearray()
        self.doc = {
            'asset': {'version': '2.0', 'generator': 'Noah Aurora / procedural companion'},
            'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [], 'meshes': [], 'materials': [],
            'accessors': [], 'bufferViews': [], 'animations': [],
        }

    def add(self, key, entry):
        index = len(self.doc[key])
        self.doc[key].append(entry)
        return index

    def accessor(self, values, width, *, index=False, target=None, bounds=False):
        while len(self.data) % 4:
            self.data.append(0)
        start = len(self.data)
        flattened = [x for row in values for x in row] if width > 1 else values
        self.data.extend(struct.pack(f'<{len(flattened)}{"H" if index else "f"}', *flattened))
        view = {'buffer': 0, 'byteOffset': start, 'byteLength': len(self.data)-start}
        if target:
            view['target'] = target
        entry = {'bufferView': self.add('bufferViews', view), 'componentType': 5123 if index else 5126,
                 'count': len(values), 'type': 'SCALAR' if width == 1 else f'VEC{width}'}
        if bounds:
            axes = [values] if width == 1 else list(zip(*values))
            entry.update(min=[min(axis) for axis in axes], max=[max(axis) for axis in axes])
        return self.add('accessors', entry)

    def material(self, name, tint, metallic, roughness, *, coat=0, glow=None):
        entry = {'name': name, 'pbrMetallicRoughness': {'baseColorFactor': color(tint)+[1],
                 'metallicFactor': metallic, 'roughnessFactor': roughness}}
        extensions = {}
        if coat:
            extensions['KHR_materials_clearcoat'] = {'clearcoatFactor': coat, 'clearcoatRoughnessFactor': .23}
        if glow:
            tint, power = glow
            entry['emissiveFactor'] = color(tint)
            extensions['KHR_materials_emissive_strength'] = {'emissiveStrength': power}
        if extensions:
            entry['extensions'] = extensions
        return self.add('materials', entry)

    def glow_material(self, tint=(186, 106, 252)):
        """A tiny generated alpha ramp, not a texture taken from the reference."""
        side = 48
        pixels = bytearray()
        for y in range(side):
            pixels.append(0)  # PNG row filter: none.
            for x in range(side):
                r = m.hypot((x+.5)*2/side-1, (y+.5)*2/side-1)
                alpha = max(0., m.exp(-4.2*r*r)-m.exp(-4.2)) * .67
                pixels.extend((*tint, round(255*alpha)))

        def chunk(kind, data):
            return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind+data))

        png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 6, 0, 0, 0))
               + chunk(b'IDAT', zlib.compress(pixels, 9)) + chunk(b'IEND', b''))
        self.data.extend(bytes(-len(self.data) % 4))
        view = self.add('bufferViews', {'buffer': 0, 'byteOffset': len(self.data), 'byteLength': len(png)})
        self.data.extend(png)
        self.doc.setdefault('images', [])
        self.doc.setdefault('textures', [])
        image = self.add('images', {'bufferView': view, 'mimeType': 'image/png'})
        texture = self.add('textures', {'source': image})
        return self.add('materials', {'name': 'Soft violet phosphor halo', 'alphaMode': 'BLEND',
                        'pbrMetallicRoughness': {'baseColorTexture': {'index': texture}, 'metallicFactor': 0},
                        'extensions': {'KHR_materials_unlit': {}}})

    def glow_plane(self, name, parent, mat, x, y, z, size):
        vertices = [(x-size, y-size, z), (x+size, y-size, z), (x+size, y+size, z), (x-size, y+size, z)]
        nid = self.mesh(name, parent, vertices, [(0, 0, 1)]*4, [0, 1, 2, 0, 2, 3], mat)
        mesh = self.doc['meshes'][self.doc['nodes'][nid]['mesh']]
        mesh['primitives'][0]['attributes']['TEXCOORD_0'] = self.accessor([(0, 0), (1, 0), (1, 1), (0, 1)], 2)

    def node(self, name, parent=None, *, offset=None, rotation=None, mesh=None):
        entry = {'name': name}
        if offset is not None:
            entry['translation'] = offset
        if rotation is not None:
            entry['rotation'] = rotation
        if mesh is not None:
            entry['mesh'] = mesh
        nid = self.add('nodes', entry)
        if parent is not None:
            self.doc['nodes'][parent].setdefault('children', []).append(nid)
        return nid

    def mesh(self, name, parent, vertices, normals, indices, mat):
        pos = self.accessor(vertices, 3, target=34962, bounds=True)
        norm = self.accessor(normals, 3, target=34962)
        faces = self.accessor(indices, 1, index=True, target=34963)
        mesh = self.add('meshes', {'name': name, 'primitives': [
            {'attributes': {'POSITION': pos, 'NORMAL': norm}, 'indices': faces, 'material': mat},
        ]})
        return self.node(name, parent, mesh=mesh)

    def surface(self, name, parent, mat, fn, rings=28, sides=72):
        points, normals, faces = [], [], []
        delta = .0002
        for i in range(rings+1):
            v = i/rings
            for j in range(sides):
                angle = TAU*j/sides
                points.append(fn(v, angle))
                dv = sub(fn(min(1, v+delta), angle), fn(max(0, v-delta), angle))
                v_normal = min(1-delta, max(delta, v))
                da = sub(fn(v_normal, angle+delta), fn(v_normal, angle-delta))
                normals.append(unit(cross(da, dv)))
                if i < rings:
                    a, b = i*sides+j, i*sides+(j+1)%sides
                    faces.extend((a, b, b+sides, a, b+sides, a+sides))
        return self.mesh(name, parent, points, normals, faces, mat)

    def capsule(self, name, parent, mat, center, radii, *, power=1, sides=56, rings=24):
        cx, cy, cz = center
        rx, ry, rz = radii

        def fn(v, t):
            angle = (v-.5)*m.pi
            r = signed_power(m.cos(angle), power)
            return (cx+rx*r*signed_power(m.cos(t), power), cy+ry*signed_power(m.sin(angle), power),
                    cz-rz*r*signed_power(m.sin(t), power))
        return self.surface(name, parent, mat, fn, rings, sides)

    def tube(self, name, parent, mat, path, radius, *, steps=32, sides=12, taper=False):
        def fn(v, t):
            p = path(v)
            tangent = unit(sub(path(min(1, v+.001)), path(max(0, v-.001))))
            ref = (0, 0, 1) if abs(tangent[2]) < .98 else (0, 1, 0)
            e1 = unit(cross(tangent, ref))
            e2 = cross(tangent, e1)
            r = radius * (min(1, .08+10*min(v, 1-v)) if taper else 1)
            return tuple(p[i]+r*(m.cos(t)*e1[i]+m.sin(t)*e2[i]) for i in range(3))
        return self.surface(name, parent, mat, fn, steps, sides)

    def clip(self, name, times, channels):
        entry = {'name': name, 'channels': [], 'samplers': []}
        keyframes = self.accessor(times, 1, bounds=True)
        for nid, path, values in channels:
            entry['channels'].append({'sampler': len(entry['samplers']), 'target': {'node': nid, 'path': path}})
            entry['samplers'].append({'input': keyframes, 'output': self.accessor(values, len(values[0])),
                                      'interpolation': 'LINEAR'})
        self.add('animations', entry)

    def write(self, destination):
        self.data.extend(bytes(-len(self.data) % 4))
        self.doc['buffers'] = [{'byteLength': len(self.data)}]
        self.doc['extensionsUsed'] = ['KHR_materials_clearcoat', 'KHR_materials_emissive_strength', 'KHR_materials_unlit']
        meta = json.dumps(self.doc, separators=(',', ':')).encode()
        meta += b' ' * (-len(meta) % 4)
        destination.write_bytes(struct.pack('<4sII', b'glTF', 2, 28+len(meta)+len(self.data)) +
                                struct.pack('<I4s', len(meta), b'JSON') + meta +
                                struct.pack('<I4s', len(self.data), b'BIN\0') + self.data)


def quat(axis, angle):
    out = [0., 0., 0., m.cos(angle/2)]
    out[axis] = m.sin(angle/2)
    return out


def build(destination):
    g = GLB()
    ceramic = g.material('Lilac ceramic · pearlescent lacquer', 'ad8bd4', .34, .33, coat=.55)
    arm_mat = g.material('Muted arm ceramic', 'ae88c8', .33, .35, coat=.5)
    seam = g.material('Dark violet panel gaskets', '513a70', .47, .46)
    satin = g.material('Anodized titanium', '453653', .67, .32, coat=.27)
    bezel = g.material('Glossy indigo visor surround', '2e214d', .46, .28, coat=.5)
    glass = g.material('Obsidian display glass', '130f2d', .09, .29, coat=.34)
    inset = g.material('Chest medallion amethyst', '65446e', .52, .39, coat=.49)
    edge = g.material('Polished rose titanium trim', 'bd89b1', .55, .24, coat=.5)
    eye = g.material('Amethyst display phosphor', 'eccdff', .04, .29, glow=('e1a8ff', 2.8))
    eye_halo = g.glow_material()
    core_halo = g.glow_material((255, 171, 111))
    star = g.material('Peach star facets', 'ffd2a7', .31, .23, coat=.5, glow=('ffc092', 1.20))
    star_dim = g.material('Rose star facets', 'e6a5bb', .38, .28, coat=.6, glow=('ed91b9', .29))
    core_pulse = g.material('Warm core center', 'fff0c7', .24, .27, glow=('ffcda0', .9))

    root = g.node('AuroraCompanion')
    hover = g.node('AuroraHover', root)
    chassis = g.node('AuroraChassis', hover)
    gaze = g.node('AuroraGaze', chassis, offset=(0, 1.375, .005))
    head = g.node('AuroraHead', gaze)
    g.doc['nodes'][head]['scale'] = [.96, 1, 1]
    display = g.node('AuroraDisplay', head, offset=(0, -.045, 0))
    # Broad squircle helmet; separate front gasket and glass are genuinely curved meshes.
    def helmet(v, a):
        s = (v-.5)*m.pi
        r = m.cos(s)**.55
        return (.594*r*signed_power(m.cos(a), .79), .495*r*signed_power(m.sin(a), .73), .421*m.sin(s))
    g.surface('Continuous ceramic helmet', head, ceramic, helmet, 42, 96)

    def lens(v, a, sizes, depth, z, power):
        s = (v-.5)*m.pi
        r = m.cos(s)**.48
        return (sizes[0]*r*signed_power(m.cos(a), power), .012+sizes[1]*r*signed_power(m.sin(a), power), z+depth*m.sin(s))
    g.surface('Recessed rounded face gasket', display, bezel,
              lambda v, a: lens(v, a, (.527, .360), .168, .278, .65), 38, 96)
    g.surface('Curved solid display glass', display, glass,
              lambda v, a: lens(v, a, (.508, .338), .165, .304, .65), 38, 96)

    for sign, side in ((-1, 'Left'), (1, 'Right')):
        g.capsule(f'{side} audio housing gasket', head, seam, (sign*.557, -.012, -.018), (.089, .254, .157), power=.68)
        g.capsule(f'{side} audio housing', head, ceramic, (sign*.589, -.012, -.023), (.069, .236, .134), power=.68)
        g.capsule(f'{side} acoustic inset', head, satin, (sign*.635, -.011, -.027), (.025, .168, .084), power=.76, sides=36)
        # Panel lines follow the ceramic's actual surface, from visor lip around the back.
        def seam_curve(v, sign=sign):
            angle = m.pi/2 + sign*.63
            x, y, z = helmet(.15+.53*v, angle)
            return (x*1.001, y*1.001, z)
        g.tube(f'{side} helmet service seam', head, seam, seam_curve, .0022, steps=24, sides=8)
        eyelid = g.node(f'AuroraEye{side}', display, offset=(sign*.207, -.051, .455))

        def eye_arc(v, sign=sign):
            angle = .09 + v*(m.pi-.18)
            x = .089*m.cos(angle)
            y = .078*m.sin(angle)
            fx, fy, power = (sign*.207+x)/.508, (y-.063)/.338, .65
            ring = (abs(fx)**(2/power)+abs(fy)**(2/power))**(power/2)
            face_z = .304+.165*m.sqrt(max(0, 1-ring**(2/.48)))
            return (x, y, face_z-.455+.018)
        g.glow_plane(f'{side} eye soft violet glow', eyelid, eye_halo, 0, .048, .029, .153)
        g.tube(f'{side} luminous eye', eyelid, eye, eye_arc, .0125, taper=True)

    g.capsule('Neck isolation ring', chassis, satin, (0, .902, -.018), (.222, .078, .183), power=.63)
    g.capsule('Neck upper polished collar', chassis, edge, (0, .934, -.018), (.210, .025, .174), power=.54)

    def body(v, theta):
        a = (v-.5)*m.pi
        y = .449+.448*m.sin(a)
        r = m.cos(a)**.83 * (1+.205*m.sin(a))
        return (.376*r*m.cos(theta), y, -.250*r*m.sin(theta)-.006)
    g.surface('Pear-shaped floating capsule chassis', chassis, ceramic, body, 42, 84)

    for index, angle in enumerate((-m.pi/2, m.pi/2, .23, m.pi-.23)):
        def panel_curve(v, angle=angle):
            x, y, z = body(.055+.897*v, angle)
            return (x*1.002, y, z*1.002)
        g.tube(f'Chassis panel line {index+1}', chassis, seam, panel_curve, .0024, steps=36, sides=8)

    arms = []
    for sign, side in ((-1, 'Left'), (1, 'Right')):
        arm = g.node(f'AuroraArm{side}', chassis, offset=(sign*.334, .755, -.014), rotation=quat(2, sign*.32))
        arms.append(arm)
        g.capsule(f'{side} shoulder pivot', arm, satin, (0, -.029, -.018), (.075, .080, .085), sides=40)
        g.capsule(f'{side} tapered fin', arm, arm_mat, (sign*.022, -.195, .027), (.107, .235, .113), power=.93)
        g.capsule(f'{side} articulated liner', arm, seam, (-sign*.048, -.173, -.020), (.051, .154, .083), sides=40)

    medallion = g.node('Chest medallion', chassis, offset=(0, .545, .238))
    def badge(v, a, x, y, depth, offset):
        s = (v-.5)*m.pi
        r = m.cos(s)**.69
        return (x*r*m.cos(a), y*r*m.sin(a), offset+depth*m.sin(s))
    for label, mat, dims in (
        ('Core seal gasket', satin, (.166, .167, .025, 0)),
        ('Polished medallion rim', edge, (.157, .157, .025, .011)),
        ('Amethyst enamel inset', inset, (.139, .139, .030, .014)),
    ):
        g.surface(label, medallion, mat, lambda v, a, dims=dims: badge(v, a, *dims), 22, 56)
    points = [(0, .115), (-.031, .038), (-.109, 0), (-.030, -.036),
              (0, -.110), (.031, -.035), (.112, 0), (.032, .037)]
    for i in range(8):
        a, b = points[i], points[(i+1)%8]
        verts = [(0, 0, .091), (*a, .048), (*b, .048)]
        n = unit(cross(sub(verts[1], verts[0]), sub(verts[2], verts[0])))
        g.mesh(f'Star facet {i+1}', medallion, verts, [n]*3, [0, 1, 2], star if i%3 else star_dim)
    g.glow_plane('Warm star halo', medallion, core_halo, 0, 0, .086, .148)
    g.capsule('AuroraCoreLight', medallion, core_pulse, (0, 0, .075), (.022, .023, .018), sides=32, rings=16)

    # Rigid sections animate as articulated mechanical joints; no invented humanoid legs.
    def seq(axis, angles):
        return [quat(axis, a) for a in angles]

    left, right = arms
    g.clip('Idle', [0., 1., 2., 3., 4.], [
        (hover, 'translation', [(0, y, 0) for y in (0, .025, .039, .019, 0)]),
        (head, 'rotation', seq(1, (0, .045, 0, -.045, 0))),
        (left, 'rotation', seq(2, (-.32, -.36, -.34, -.29, -.32))),
        (right, 'rotation', seq(2, (.32, .29, .34, .36, .32))),
    ])
    g.clip('Walk', [0., .36, .72, 1.08, 1.44], [
        (hover, 'translation', [(0, y, 0) for y in (0, .044, .016, .044, 0)]),
        (chassis, 'rotation', seq(0, (.075, .14, .075, .14, .075))),
    ])
    g.clip('Wave', [0., .35, .63, .88, 1.13, 1.65], [
        (right, 'rotation', seq(2, (.32, 1.52, 1.12, 1.52, 1.12, .32))),
        (head, 'rotation', seq(2, (0, -.06, -.04, -.06, -.04, 0))),
    ])
    for name, joint, axis, angles in (
        ('Bow', chassis, 0, (0, .36, .34, 0)),
        ('Look_around', head, 1, (0, .37, -.37, 0)),
        ('Yes', head, 0, (0, .16, -.10, 0)),
        ('No', head, 1, (0, .24, -.24, 0)),
        ('Present', right, 2, (.32, 1.09, 1.09, .32)),
        ('Think', head, 2, (0, -.15, -.10, 0)),
        ('Dance', chassis, 2, (0, .18, -.18, 0)),
    ):
        g.clip(name, [0., .45, 1.0, 1.5], [(joint, 'rotation', seq(axis, angles))])
    for name, dy, tilt in (('Sit', -.09, .07), ('Sleep', -.10, .15)):
        g.clip(name, [0., .42, .9], [(hover, 'translation', [(0, 0, 0), (0, dy, 0), (0, dy, 0)]),
                                     (head, 'rotation', seq(0, (0, tilt, tilt)))])
    g.write(destination)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUT)
    build(parser.parse_args().output)
