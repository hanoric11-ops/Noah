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

        texture = self.png(side, side, pixels)
        return self.add('materials', {'name': 'Soft violet phosphor halo', 'alphaMode': 'BLEND',
                        'pbrMetallicRoughness': {'baseColorTexture': {'index': texture}, 'metallicFactor': 0},
                        'extensions': {'KHR_materials_unlit': {}}})

    def png(self, width, height, pixels):
        def chunk(kind, data):
            return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind+data))

        png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
               + chunk(b'IDAT', zlib.compress(pixels, 9)) + chunk(b'IEND', b''))
        self.data.extend(bytes(-len(self.data) % 4))
        view = self.add('bufferViews', {'buffer': 0, 'byteOffset': len(self.data), 'byteLength': len(png)})
        self.data.extend(png)
        self.doc.setdefault('images', [])
        self.doc.setdefault('textures', [])
        image = self.add('images', {'bufferView': view, 'mimeType': 'image/png'})
        return self.add('textures', {'source': image})

    def ceramic_finish(self):
        """Tile-free, low-contrast roughness variation; keep the glaze clean."""
        size = 192
        pixels = bytearray()
        for j in range(size):
            pixels.append(0)
            for i in range(size):
                u, v = TAU*i/size, TAU*j/size
                cloud = m.sin(3*u+2*m.sin(v))*m.cos(2*v-u)
                fine = m.sin(29*u+11*v)*m.cos(19*v-13*u)
                pixels.extend((255, round(229+10*cloud+4*fine), 255, 255))
        return self.png(size, size, pixels)

    def eye_emission(self):
        """Static open-eye phosphor for GLB viewers without Noah's shader."""
        w, h = 384, 192
        pixels = bytearray()
        for j in range(h):
            pixels.append(0)
            y = .38-.76*(j+.5)/h
            for i in range(w):
                x = 1.10*(i+.5)/w-.55
                dx = abs(abs(x)-.202)
                py = y+.092
                angle = min(m.pi/2, max(.14, m.atan2(py/.074, dx/.091)))
                distance = m.hypot(dx-.091*m.cos(angle), py-.074*m.sin(angle))
                core = m.exp(-.5*(distance/.0075)**2)
                bloom = m.exp(-.5*(distance/.021)**2)
                spread = m.exp(-.5*(distance/.041)**2)
                linear = (.62*core+.081*bloom+.015*spread, .37*core+.033*bloom+.006*spread,
                          .95*core+.175*bloom+.036*spread)
                rgb = [round(255*min(1., 12.92*c if c < .0031308 else 1.055*c**(1/2.4)-.055)) for c in linear]
                pixels.extend((*rgb, 255))
        texture = self.png(w, h, pixels)
        # glTF defaults to REPEAT. Never tile the visor, even if an older
        # viewer transforms these UVs beyond their normal range.
        self.doc.setdefault('samplers', [])
        self.doc['textures'][texture]['sampler'] = self.add('samplers', {'wrapS': 33071, 'wrapT': 33071})
        return texture

    def display_tint(self):
        """Soft optical tint with a desaturated reflection near the top of the glass."""
        width, height = 128, 88
        pixels = bytearray()
        for j in range(height):
            pixels.append(0)
            y = .38-.76*(j+.5)/height
            for i in range(width):
                x = 1.10*(i+.5)/width-.55
                edge = min(1., (abs(x)/.51)**2.5+(abs(y+.022)/.36)**2.8)
                stripe = m.exp(-.5*((y-.151+.17*abs(x))/.037)**2)
                glint = m.exp(-.5*((abs(x)-.163)/.071)**2)*stripe
                pixels.extend((round(21+10*edge+4*stripe), round(16+8*edge+12*glint),
                               round(39+14*edge+30*glint), 255))
        return self.png(width, height, pixels)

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

    def surface(self, name, parent, mat, fn, rings=28, sides=72, shade=None, uv=None, uv_emission=None, start_normal=None):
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
                normals.append(start_normal if i == 0 and start_normal else unit(cross(da, dv)))
                if i < rings:
                    a, b = i*sides+j, i*sides+(j+1)%sides
                    if i != 0 or not start_normal:
                        faces.extend((a, b, b+sides))
                    faces.extend((a, b+sides, a+sides))
        nid = self.mesh(name, parent, points, normals, faces, mat)
        attrs = self.doc['meshes'][self.doc['nodes'][nid]['mesh']]['primitives'][0]['attributes']
        if uv:
            attrs['TEXCOORD_0'] = self.accessor([uv(point) for point in points], 2, target=34962)
        if uv_emission:
            attrs['TEXCOORD_1'] = self.accessor([uv_emission(point) for point in points], 2, target=34962)
        if shade:
            attrs['COLOR_0'] = self.accessor([shade(point, normal) for point, normal in zip(points, normals)],
                                             3, target=34962)
        return nid

    def capsule(self, name, parent, mat, center, radii, *, power=1, sides=56, rings=24, uv=None):
        cx, cy, cz = center
        rx, ry, rz = radii

        def fn(v, t):
            angle = (v-.5)*m.pi
            r = signed_power(m.cos(angle), power)
            return (cx+rx*r*signed_power(m.cos(t), power), cy+ry*signed_power(m.sin(angle), power),
                    cz-rz*r*signed_power(m.sin(t), power))
        return self.surface(name, parent, mat, fn, rings, sides, uv=uv)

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
    ceramic = g.material('Lavender pearlescent ceramic', 'ae94da', .26, .33, coat=.42)
    body_mat = g.material('Periwinkle pearlescent chassis', '8773b4', .24, .37, coat=.36)
    arm_mat = g.material('Muted lilac fin ceramic', '9a80bf', .24, .38, coat=.43)
    finish = g.ceramic_finish()
    for material in (ceramic, body_mat, arm_mat):
        pbr = g.doc['materials'][material]['pbrMetallicRoughness']
        pbr['roughnessFactor'] /= .9
        pbr['metallicRoughnessTexture'] = {'index': finish}
    seam = g.material('Dark violet panel gaskets', '654b88', .47, .46)
    satin = g.material('Anodized titanium', '453653', .67, .32, coat=.27)
    bezel = g.material('Glossy indigo visor surround', '2e214d', .46, .28, coat=.5)
    glass = g.material('Smoked indigo glass with embedded emissive display', 'ffffff', .12, .38,
                       coat=.28, glow=('ffffff', 2.25))
    g.doc['materials'][glass]['pbrMetallicRoughness']['baseColorTexture'] = {'index': g.display_tint()}
    g.doc['materials'][glass]['emissiveTexture'] = {'index': g.eye_emission(), 'texCoord': 1}
    g.doc['materials'][glass]['extras'] = {'eyeDisplay': 'aurora-single-curve-v1'}
    inset = g.material('Chest medallion amethyst', '65446e', .52, .39, coat=.49)
    edge = g.material('Polished rose titanium trim', 'bd89b1', .55, .24, coat=.5)
    core_halo = g.glow_material((255, 171, 111))
    star = g.material('Peach star facets', 'ffcbac', .29, .27, coat=.46, glow=('ffc092', .86))
    star_dim = g.material('Rose star facets', 'db90ae', .37, .30, coat=.56, glow=('ed91b9', .23))
    core_pulse = g.material('Warm core center', 'fff0c7', .24, .27, glow=('ffcda0', .9))

    root = g.node('AuroraCompanion')
    hover = g.node('AuroraHover', root)
    chassis = g.node('AuroraChassis', hover)
    gaze = g.node('AuroraGaze', chassis, offset=(0, 1.375, .005))
    head = g.node('AuroraHead', gaze)
    g.doc['nodes'][head]['scale'] = [.94, .955, 1]
    g.doc['nodes'][head]['translation'] = [0, -.017, 0]
    display = g.node('AuroraDisplay', head)

    def soft_loft(rows, v):
        """Interpolate cross-sections with bounded cubic curvature."""
        f = v*(len(rows)-1)
        i = min(len(rows)-2, int(f))
        t = f-i
        a, b, c, d = (rows[min(len(rows)-1, max(0, j))] for j in (i-1, i, i+1, i+2))
        values = []
        for p0, p1, p2, p3 in zip(a, b, c, d):
            k = .5*((2*p1)+(-p0+p2)*t+(2*p0-5*p1+4*p2-p3)*t*t+(-p0+3*p1-3*p2+p3)*t*t*t)
            values.append(min(max(p1, p2), max(min(p1, p2), k)))
        return values

    # Exterior rings are continuous into the ceramic lip. The front glass is a
    # shallow inset patch filling that opening, not a separate bulb on the helmet.
    rows = [(.001, .001, 0, -.434), (.27, .23, 0, -.414), (.45, .37, 0, -.349),
            (.55, .442, 0, -.242), (.592, .48, 0, -.078), (.600, .492, 0, .071),
            (.590, .486, 0, .202), (.574, .462, -.002, .294), (.552, .423, -.011, .356),
            (.525, .377, -.018, .383), (.508, .353, -.022, .384)]

    def helmet(v, angle):
        rx, ry, cy, z = soft_loft(rows, v)
        # Close the rear with an actual pole and a rounded, smooth cap.
        if v <= .2:
            t = v/.2
            z = -.434 + t*t*(.084 + .001*t)
            rx -= .001*(1-t)**2
            ry -= .001*(1-t)**2
        power = 1.0-.36*v
        x = rx*signed_power(m.cos(angle), power)
        upper = max(0., m.sin(angle))
        crown = .135 * (1-v)**.55 * min(1., rx/.54)**2 * abs(m.cos(angle))**1.55 * upper
        return (x, cy+ry*signed_power(m.sin(angle), power)-crown, z)

    def shell_shade(point, normal):
        x, y, z = point
        lower = max(0., -y/.5)
        side = abs(x)/.6
        return (.96-.15*lower, .89-.21*lower-.10*side, 1.0-.04*lower)

    g.surface('Continuous ceramic helmet and display lip', head, ceramic, helmet, 62, 104, shade=shell_shade, start_normal=(0, 0, -1),
              uv=lambda p: (.5+p[0]/1.24, .5+(p[1]+.24*p[2])/1.26))

    def visor(v, angle, *, border=False):
        radius = max(0.000001, 1-v)
        w, h, power = ((.512, .357, .64) if border else (.490, .335, .64))
        xx, yy = radius*w*signed_power(m.cos(angle), power), radius*h*signed_power(m.sin(angle), power)
        # Only thirty millimetres of dome over the aperture in these model units.
        z = .383+.027*(1-radius**3)**.72 if border else .388+.030*(1-radius**3)**.72
        return (xx, yy-.022, z)

    g.surface('Inset charcoal display gasket', display, bezel,
              lambda v, a: visor(v, a, border=True), 26, 96)
    g.surface('AuroraVisor', display, glass, visor, 36, 120,
              uv=lambda pt: (.5+pt[0]/1.10, .5-pt[1]/.76),
              uv_emission=lambda pt: (.5+pt[0]/1.10, .5-pt[1]/.76))

    # Named pivots are reference marks only; the eyes are pixels on the curved glass.
    for sign, side in ((-1, 'Left'), (1, 'Right')):
        g.node(f'AuroraEye{side}', display, offset=(sign*.205, -.085, .420))
        g.capsule(f'{side} audio housing gasket', head, seam, (sign*.566, -.015, -.027), (.084, .232, .171), power=.73)
        g.capsule(f'{side} ceramic audio cover', head, ceramic, (sign*.591, -.015, -.023),
                  (.066, .218, .151), power=.73, sides=48, rings=22,
                  uv=lambda p: (.5+(p[2]+.023)/.31, .5+(p[1]+.015)/.45))
        # Layer the side cartridge into the cover. Cutout silhouettes follow
        # the capsule instead of floating in a single plane in side views.
        def cartridge(label, material, x, width, height, depth):
            g.capsule(f'{side} {label}', head, material, (sign*x, -.013, -.020),
                      (width, height, depth), power=.73, sides=32, rings=15)
        cartridge('audio cartridge shadow seal', seam, .628, .031, .180, .121)
        cartridge('machined violet inset', satin, .645, .017, .162, .102)
        for line in range(4):
            dy = (line-1.5)*.031
            half_length = .041 + .007*(1-abs(dy)/.050)
            face_x = .645+.017*(1-(abs(dy)/.162)**2)**.5
            g.capsule(f'{side} grille slot {line+1}', head, seam, (sign*(face_x-.001), -.013+dy, -.020),
                      (.003, .0042, half_length), power=.78, sides=24, rings=12)
        for vertical in (-1, 1):
            g.capsule(f'{side} cartridge retaining pin {vertical}', head, edge,
                      (sign*.657, -.013+vertical*.116, -.020), (.003, .009, .009), sides=20, rings=10)
        # Two fine front-to-back panel cuts on the top shell and a side return.
        def service_cut(v, sign=sign):
            x, y, z = helmet(.26+.694*v, m.pi/2-sign*.56)
            return x*1.004, y*1.004, z+.001
        g.tube(f'{side} front crown panel seam', head, seam, service_cut, .0030, steps=36, sides=8, taper=True)

        def audio_join(v, sign=sign):
            a = (v-.5)*m.pi*.84
            return sign*(.600+.016*m.cos(a)), -.016+.211*m.sin(a), .103+.013*m.cos(a)
        g.tube(f'{side} rim fillet line', head, edge, audio_join, .004, steps=30, sides=8, taper=True)

    # Neck assembly is fixed to the torso. The opaque inner spindle fills
    # the gap when the head tilts; only thin curved rings read from the front.
    def neck_profile(v, theta):
        a = (v-.5)*m.pi
        y = .912+.085*m.sin(a)
        r = m.cos(a)**.62*(1+.075*m.sin(a))
        return (.184*r*m.cos(theta), y, -.018-.145*r*m.sin(theta))
    g.surface('Recessed neck spindle', chassis, satin, neck_profile, 22, 56)
    for name, material, y, rx, rz, gauge in (
        ('Shoulder deck socket', seam, .872, .209, .169, .013),
        ('Neck isolation gasket', seam, .903, .188, .150, .010),
        ('Neck upper chamfer', edge, .935, .185, .146, .0055),
        ('Neck lower chamfer', satin, .886, .200, .161, .007),
    ):
        def ring(v, theta, y=y, rx=rx, rz=rz, gauge=gauge):
            a = TAU*v
            return ((rx+gauge*m.cos(a))*m.cos(theta), y+gauge*m.sin(a),
                    -.018-(rz+gauge*m.cos(a))*m.sin(theta))
        g.surface(name, chassis, material, ring, 10, 56)

    def body(v, theta):
        a = (v-.5)*m.pi
        y = .449+.448*m.sin(a)
        r = m.cos(a)**.83 * (1+.205*m.sin(a))
        return (.376*r*m.cos(theta), y, -.250*r*m.sin(theta)-.006)
    def body_shade(point, normal):
        x, y, z = point
        collar = .27*m.exp(-.5*((y-.841)/.054)**2)
        side = .13*abs(x)/.38
        lower = .12*max(0, (.36-y)/.36)
        socket = .15*m.exp(-.5*(((abs(x)-.337)/.063)**2+((y-.745)/.077)**2+((z+.035)/.122)**2))
        return (.91-collar-side-lower-socket, .86-collar-side-lower-socket,
                .99-collar*.7-lower-socket*.7)
    g.surface('Pear-shaped floating capsule chassis', chassis, body_mat, body, 42, 84, shade=body_shade,
              uv=lambda p: (.5+p[0]/.83, .05+.86*p[1]+.14*p[2]))

    for index, angle in enumerate((-m.pi/2, m.pi/2, -.76, -m.pi+.76)):
        def panel_curve(v, angle=angle):
            x, y, z = body(.055+.897*v, angle)
            return (x*1.001, y, z*1.001)
        g.tube(f'Chassis panel line {index+1}', chassis, seam, panel_curve, .0019, steps=38, sides=7, taper=True)

    arms = []
    for sign, side in ((-1, 'Left'), (1, 'Right')):
        arm = g.node(f'AuroraArm{side}', chassis, offset=(sign*.348, .754, -.047), rotation=quat(2, sign*.32))
        arms.append(arm)
        # The socket belongs to the torso; only the ceramic arm rotates.
        g.capsule(f'{side} recessed shoulder socket', chassis, seam,
                  (sign*.326, .739, -.035), (.056, .081, .079), power=.62, sides=40)
        g.capsule(f'{side} inset hinge tongue', arm, satin,
                  (-sign*.012, -.016, .012), (.048, .051, .059), power=.63, sides=40)
        def fin(v, angle, sign=sign):
            a = (v-.5)*m.pi
            y = -.188+.216*m.sin(a)
            r = m.cos(a)**.92 * (1+.13*m.sin(a))
            return sign*(.031+.063*(.5-v))+.086*r*m.cos(angle), y, .022-.112*r*m.sin(angle)
        def fin_shade(point, normal, sign=sign):
            inner = max(0., -sign*normal[0])
            heel = min(1., max(0., (point[1]+.21)/.22))
            return (.96-.32*inner*heel, .89-.31*inner*heel, 1.-.19*inner*heel)
        g.surface(f'{side} tapered fin', arm, arm_mat, fin, 28, 60, shade=fin_shade,
                  uv=lambda p: (.5+p[2]/.29, .87+1.75*p[1]))

    medallion = g.node('Chest medallion', chassis, offset=(0, .522, .235))
    def badge(v, a, x, y, depth, offset):
        s = (v-.5)*m.pi
        r = m.cos(s)**.69
        return (x*r*m.cos(a), y*r*m.sin(a), offset+depth*m.sin(s))
    for label, mat, dims in (
        ('Core seal gasket', satin, (.154, .156, .016, 0)),
        ('Polished medallion rim', edge, (.149, .150, .014, .004)),
        ('Amethyst enamel inset', inset, (.137, .139, .024, .009)),
    ):
        def enamel_shade(point, normal):
            x, y, z = point
            r = m.hypot(x/.137, y/.139)
            recess = max(0., (r-.53)/.47)**1.6
            bounce = max(0., -y/.139)
            return (.92-.32*recess+.08*bounce, .84-.29*recess, .98-.18*recess)
        g.surface(label, medallion, mat, lambda v, a, dims=dims: badge(v, a, *dims), 18, 48,
                  shade=enamel_shade if mat == inset else None)
    points = [(0, .115), (-.031, .038), (-.109, 0), (-.030, -.036),
              (0, -.110), (.031, -.035), (.112, 0), (.032, .037)]
    for i in range(8):
        a, b = points[i], points[(i+1)%8]
        verts = [(0, 0, .072), (*a, .033), (*b, .033)]
        n = unit(cross(sub(verts[1], verts[0]), sub(verts[2], verts[0])))
        g.mesh(f'Star facet {i+1}', medallion, verts, [n]*3, [0, 1, 2], star if i%3 else star_dim)
    g.glow_plane('Warm star halo', medallion, core_halo, 0, 0, .037, .131)
    g.capsule('AuroraCoreLight', medallion, core_pulse, (0, 0, .075), (.017, .018, .012), sides=24, rings=12)

    # Rigid sections animate as articulated mechanical joints; no invented humanoid legs.
    def seq(axis, angles):
        return [quat(axis, a) for a in angles]

    left, right = arms

    def shoulder(side, angles):
        # Positive angles are outward on each side. Keep the hinge tongue in
        # the socket and the detached tip away from the belly / helmet.
        return seq(2, [side*min(1.40, max(.27, angle)) for angle in angles])
    g.clip('Idle', [0., 1., 2., 3., 4.], [
        (hover, 'translation', [(0, y, 0) for y in (0, .025, .039, .019, 0)]),
        (head, 'rotation', seq(1, (0, .045, 0, -.045, 0))),
        (left, 'rotation', shoulder(-1, (.32, .36, .34, .29, .32))),
        (right, 'rotation', shoulder(1, (.32, .29, .34, .36, .32))),
    ])
    # Travel is a hover cycle, not a humanoid walk: the paddles trim the
    # pitch while the head steadies itself against the chassis movement.
    g.clip('Walk', [0., .24, .48, .72, .96, 1.20, 1.44], [
        (hover, 'translation', [(0, y, 0) for y in (.018, .039, .051, .035, .014, .008, .018)]),
        (chassis, 'rotation', seq(0, (.080, .101, .111, .091, .069, .065, .080))),
        (head, 'rotation', seq(0, (-.036, -.052, -.060, -.046, -.028, -.026, -.036))),
        (left, 'rotation', shoulder(-1, (.34, .37, .39, .36, .32, .31, .34))),
        (right, 'rotation', shoulder(1, (.34, .36, .38, .37, .33, .31, .34))),
    ])
    g.clip('Wave', [0., .16, .39, .58, .77, .96, 1.15, 1.42, 1.72], [
        (right, 'rotation', shoulder(1, (.32, .29, 1.34, 1.14, 1.39, 1.15, 1.32, .48, .32))),
        (left, 'rotation', shoulder(-1, (.32, .30, .40, .42, .38, .41, .39, .34, .32))),
        (chassis, 'rotation', seq(2, (0, .019, -.066, -.051, -.071, -.049, -.060, .018, 0))),
        (head, 'rotation', seq(2, (0, -.010, .039, .031, .046, .029, .038, -.014, 0))),
        (hover, 'translation', [(0, y, 0) for y in (0, -.013, .028, .041, .043, .041, .034, .011, 0)]),
    ])
    g.clip('Present', [0., .20, .55, 1.04, 1.31, 1.6], [
        (right, 'rotation', shoulder(1, (.32, .29, 1.06, 1.10, .58, .32))),
        (chassis, 'rotation', seq(2, (0, .018, -.047, -.055, -.016, 0))),
        (head, 'rotation', seq(1, (0, 0, .12, .15, .047, 0))),
    ])
    g.clip('Bow', [0., .18, .48, .79, 1.17, 1.52], [
        (chassis, 'rotation', seq(0, (0, -.026, .26, .30, .085, 0))),
        (head, 'rotation', seq(0, (0, .024, .10, .12, -.025, 0))),
        (hover, 'translation', [(0, y, 0) for y in (0, .016, -.022, -.043, -.012, 0)]),
        (left, 'rotation', shoulder(-1, (.32, .32, .37, .40, .34, .32))),
        (right, 'rotation', shoulder(1, (.32, .32, .37, .40, .34, .32))),
    ])
    g.clip('Look_around', [0., .22, .49, .78, 1.09, 1.36, 1.64, 1.92], [
        (head, 'rotation', seq(1, (0, .085, .31, .32, -.16, -.30, -.25, 0))),
        (chassis, 'rotation', seq(1, (0, 0, .054, .080, .044, -.035, -.067, 0))),
    ])
    g.clip('Yes', [0., .15, .35, .53, .72, .91, 1.19], [
        (head, 'rotation', seq(0, (0, -.048, .18, -.048, .108, -.027, 0))),
        (chassis, 'rotation', seq(0, (0, 0, .018, .032, .014, .012, 0))),
    ])
    g.clip('No', [0., .19, .39, .60, .79, .98, 1.20], [
        (head, 'rotation', seq(1, (0, .22, -.27, .22, -.16, .054, 0))),
        (chassis, 'rotation', seq(1, (0, 0, .035, -.043, .023, -.018, 0))),
    ])
    g.clip('Think', [0., .24, .53, .92, 1.27, 1.58], [
        (head, 'rotation', seq(2, (0, .033, -.136, -.159, -.080, 0))),
        (chassis, 'rotation', seq(2, (0, 0, .018, .026, .011, 0))),
        (hover, 'translation', [(0, y, 0) for y in (0, .006, .021, .026, .014, 0)]),
    ])
    g.clip('Dance', [0., .24, .48, .72, .96, 1.20, 1.44], [
        (chassis, 'rotation', seq(2, (0, .131, 0, -.131, 0, .075, 0))),
        (head, 'rotation', seq(2, (0, -.066, -.022, .066, .022, -.035, 0))),
        (left, 'rotation', shoulder(-1, (.32, .60, .36, .93, .40, .62, .32))),
        (right, 'rotation', shoulder(1, (.32, .93, .40, .60, .36, .73, .32))),
        (hover, 'translation', [(0, y, 0) for y in (0, .049, .014, .049, .014, .032, 0)]),
    ])
    for name, dy, tilt, spread in (('Sit', -.09, .07, .35), ('Sleep', -.10, .15, .28)):
        times = [0., .18, .46, .71, 1.04]
        g.clip(name, times, [
            (hover, 'translation', [(0, y, 0) for y in (0, .012, dy*.52, dy, dy)]),
            (chassis, 'rotation', seq(0, (0, -.018, .021, .035, .035))),
            (head, 'rotation', seq(0, (0, 0, tilt*.40, tilt, tilt))),
            (left, 'rotation', shoulder(-1, (.32, .33, .36, spread, spread))),
            (right, 'rotation', shoulder(1, (.32, .33, .36, spread, spread))),
        ])
    g.write(destination)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUT)
    build(parser.parse_args().output)
