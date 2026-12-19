"""
dexasm.py - A minimal Dalvik DEX assembler.

Builds a valid `classes.dex` from a small Python DSL. Designed for tiny
hand-written activities (WebView shells etc.). Verifiable with androguard.

DEX format reference: https://source.android.com/docs/core/runtime/dex-format
"""
import struct
import zlib
import hashlib

# ---- access flags ----------------------------------------------------------
ACC_PUBLIC = 0x1
ACC_PRIVATE = 0x2
ACC_PROTECTED = 0x4
ACC_STATIC = 0x8
ACC_FINAL = 0x10
ACC_CONSTRUCTOR = 0x10000

NO_INDEX = 0xFFFFFFFF

# ---- instruction opcode table ---------------------------------------------
# mnemonic: (opcode, format, kind)
#   kind is used for ref operands: 'm' method, 'f' field, 't' type, 's' string
OP = {
    'nop':                 (0x00, '10x', None),
    'move':                (0x01, '12x', None),
    'move-object':         (0x07, '12x', None),
    'move-result':         (0x0a, '11x', None),
    'move-result-wide':    (0x0b, '11x', None),
    'move-result-object':  (0x0c, '11x', None),
    'move-exception':      (0x0d, '11x', None),
    'return-void':         (0x0e, '10x', None),
    'return':              (0x0f, '11x', None),
    'return-object':       (0x11, '11x', None),
    'const/4':             (0x12, '11n', None),
    'const/16':            (0x13, '21s', None),
    'const':               (0x14, '31i', None),
    'const-string':        (0x1a, '21c', 's'),
    'new-instance':        (0x22, '21c', 't'),
    'new-array':           (0x23, '22c', 't'),
    'check-cast':          (0x1f, '21c', 't'),
    'instance-of':         (0x20, '22c', 't'),
    'array-length':        (0x21, '12x', None),
    'goto':                (0x28, '10t', None),
    'goto/16':             (0x29, '20t', None),
    'if-eqz':              (0x38, '21t', None),
    'if-nez':              (0x39, '21t', None),
    'if-ltz':              (0x3a, '21t', None),
    'if-gez':              (0x3b, '21t', None),
    'if-gtz':              (0x3c, '21t', None),
    'if-lez':              (0x3d, '21t', None),
    'if-eq':               (0x32, '22t', None),
    'if-ne':               (0x33, '22t', None),
    'iget-object':         (0x54, '22c', 'f'),
    'iput-object':         (0x5b, '22c', 'f'),
    'sget-object':         (0x62, '21c', 'f'),
    'invoke-virtual':      (0x6e, '35c', 'm'),
    'invoke-super':        (0x6f, '35c', 'm'),
    'invoke-direct':       (0x70, '35c', 'm'),
    'invoke-static':       (0x71, '35c', 'm'),
    'invoke-virtual/range':(0x74, '3rc', 'm'),
    'invoke-super/range':  (0x75, '3rc', 'm'),
    'invoke-direct/range': (0x76, '3rc', 'm'),
    'invoke-static/range': (0x77, '3rc', 'm'),
}


def uleb128(value):
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def mutf8(s):
    """Modified UTF-8 encoding used by DEX string_data_item."""
    out = bytearray()
    for ch in s:
        o = ord(ch)
        if o == 0:
            out += b'\xc0\x80'
        elif o <= 0x7F:
            out.append(o)
        elif o <= 0x7FF:
            out.append(0xC0 | (o >> 6))
            out.append(0x80 | (o & 0x3F))
        else:
            out.append(0xE0 | (o >> 12))
            out.append(0x80 | ((o >> 6) & 0x3F))
            out.append(0x80 | (o & 0x3F))
    return bytes(out)


def utf16_len(s):
    return sum(2 if ord(c) > 0xFFFF else 1 for c in s)


class MethodRef:
    def __init__(self, cls, name, proto):
        self.cls, self.name, self.proto = cls, name, proto  # proto = (params, ret)


class FieldRef:
    def __init__(self, cls, name, typ):
        self.cls, self.name, self.type = cls, name, typ


def parse_method(ref):
    """'Lcls;->name(params)ret' -> MethodRef"""
    cls, rest = ref.split('->')
    name, sig = rest.split('(')
    params, ret = sig.split(')')
    plist = []
    i = 0
    while i < len(params):
        if params[i] == '[':
            j = i + 1
            while params[j] == '[':
                j += 1
            if params[j] == 'L':
                j = params.index(';', j)
            plist.append(params[i:j + 1])
            i = j + 1
        elif params[i] == 'L':
            j = params.index(';', i)
            plist.append(params[i:j + 1])
            i = j + 1
        else:
            plist.append(params[i])
            i += 1
    return MethodRef(cls, name, (tuple(plist), ret))


def parse_field(ref):
    """'Lcls;->name:type' -> FieldRef"""
    cls, rest = ref.split('->')
    name, typ = rest.split(':')
    return FieldRef(cls, name, typ)


def parse_proto(sig):
    """'(Landroid/os/Bundle;)V' -> (params_tuple, ret)"""
    params, ret = sig.split(')')
    params = params[1:]
    plist = []
    i = 0
    while i < len(params):
        if params[i] == '[':
            j = i + 1
            while params[j] == '[':
                j += 1
            if params[j] == 'L':
                j = params.index(';', j)
            plist.append(params[i:j + 1])
            i = j + 1
        elif params[i] == 'L':
            j = params.index(';', i)
            plist.append(params[i:j + 1])
            i = j + 1
        else:
            plist.append(params[i])
            i += 1
    return (tuple(plist), ret)


def shorty(proto):
    params, ret = proto
    def one(t):
        return 'L' if t[0] in 'L[' else t
    return one(ret) + ''.join(one(p) for p in params)


class Code:
    """Instruction buffer for one method. Supports labels."""

    def __init__(self, registers, ins):
        self.registers = registers   # total registers (locals + ins)
        self.ins = ins               # incoming argument registers
        self.items = []              # ('insn', mnemonic, args, ref) | ('label', name)
        self.labels = {}

    # registers can be given as int or 'p0'/'p1'...
    def _reg(self, r):
        if isinstance(r, str):
            assert r[0] == 'p', r
            return self.registers - self.ins + int(r[1:])
        return r

    def i(self, mnemonic, regs=None, ref=None, lit=None, label=None):
        self.items.append(('insn', mnemonic, tuple(self._reg(r) for r in (regs or [])),
                           ref, lit, label))
        return self

    def label(self, name):
        self.items.append(('label', name, None, None, None, None))
        return self

    # ---- assemble one method into code units ----
    def assemble(self):
        # first pass: sizes
        def insn_units(mn, regs, ref, lit, lab):
            fmt = OP[mn][1]
            return {'10x': 1, '11x': 1, '12x': 1, '11n': 1, '10t': 1, '20t': 2,
                    '21c': 2, '21s': 2, '21t': 2, '22c': 2, '22b': 2,
                    '22t': 2, '23x': 2, '31i': 3, '35c': 3, '3rc': 3}[fmt]

        self.labels = {}
        pos = 0
        for it in self.items:
            if it[0] == 'label':
                self.labels[it[1]] = pos
            else:
                pos += insn_units(it[1], it[2], it[3], it[4], it[5])
        total = pos

        out = bytearray()
        pc = 0
        for it in self.items:
            if it[0] == 'label':
                continue
            _, mn, regs, ref, lit, lab = it
            op, fmt, kind = OP[mn]
            n = len(regs)

            def u16(v):
                return struct.pack('<H', v & 0xFFFF)

            if fmt == '10x':
                out += bytes([op, 0])
            elif fmt == '12x':
                out += bytes([op, (regs[1] << 4) | regs[0]])
            elif fmt == '11x':
                out += bytes([op, regs[0]])
            elif fmt == '11n':
                assert n == 1
                out += bytes([op, ((lit & 0xF) << 4) | regs[0]])
            elif fmt == '10t':
                off = self.labels[lab] - pc
                out += bytes([op, off & 0xFF])
            elif fmt == '20t':
                off = self.labels[lab] - pc
                out += bytes([op, 0]) + u16(off)
            elif fmt == '21c':
                out += bytes([op, regs[0]]) + u16(self._ref_idx(ref, kind))
            elif fmt == '21s':
                out += bytes([op, regs[0]]) + u16(lit)
            elif fmt == '21t':
                off = self.labels[lab] - pc
                out += bytes([op, regs[0]]) + u16(off)
            elif fmt == '22c':
                # new-array vA, vB, type  |  iget-object vA, vB, field
                out += bytes([op, (regs[1] << 4) | regs[0]]) + u16(self._ref_idx(ref, kind))
            elif fmt == '35c':
                assert n <= 5, f'{mn} supports max 5 regs (use /range)'
                # byte0: op, byte1: A(count)<<4 | G, unit2: ref, unit3: F|E|D|C nibbles
                g = regs[4] if n == 5 else 0
                out += bytes([op, (n << 4) | g])
                out += u16(self._ref_idx(ref, kind))
                c = regs[0] if n > 0 else 0
                d = regs[1] if n > 1 else 0
                e = regs[2] if n > 2 else 0
                f = regs[3] if n > 3 else 0
                out += u16((f << 12) | (e << 8) | (d << 4) | c)
            elif fmt == '3rc':
                assert n == 2, 'range form: pass (start_reg, count)'
                start, count = regs
                out += bytes([op, count]) + u16(self._ref_idx(ref, kind)) + u16(start)
            else:
                raise NotImplementedError(fmt)
            pc += insn_units(mn, regs, ref, lit, lab)

        assert len(out) == total * 2
        return bytes(out)

    def _ref_idx(self, ref, kind):
        return self.builder.ref_index(ref, kind)


class MethodDef:
    def __init__(self, builder, name, proto, access, registers, ins):
        self.builder, self.name, self.proto = builder, name, proto
        self.access = access
        self.code = Code(registers, ins)
        self.code.builder = builder
        self.code_off = 0

    def i(self, *a, **kw):
        return self.code.i(*a, **kw)

    def label(self, *a, **kw):
        return self.code.label(*a, **kw)


class ClassDef:
    def __init__(self, builder, name, super_, access):
        self.builder = builder
        self.name, self.super, self.access = name, super_, access
        self.fields = []      # (name, type, access)
        self.methods = []     # MethodDef

    def field(self, name, typ, access=ACC_PRIVATE):
        self.fields.append((name, typ, access))
        return self

    def method(self, name, proto, access=ACC_PUBLIC, registers=0, ins=0):
        if isinstance(proto, str):
            proto = parse_proto(proto)
        m = MethodDef(self.builder, name, proto, access, registers, ins)
        self.methods.append(m)
        return m


class DexBuilder:
    def __init__(self):
        self.classes = []
        self._str_idx = {}
        self._type_idx = {}
        self._proto_idx = {}
        self._field_idx = {}
        self._method_idx = {}

    def cls(self, name, super_='Ljava/lang/Object;', access=ACC_PUBLIC):
        c = ClassDef(self, name, super_, access)
        self.classes.append(c)
        return c

    # ---- reference interning ----
    def _str(self, s):
        self._str_idx.setdefault(s, len(self._str_idx))
        return s

    def ref_index(self, ref, kind):
        if kind == 's':
            self._str(ref)
            self._types_flush = False
            return -1  # placeholder, resolved later
        if kind == 't':
            self._str(ref)
            return -1
        if kind == 'm':
            r = parse_method(ref)
            self._str(r.cls); self._str(r.name)
            for p in r.proto[0]:
                self._str(p)
            self._str(r.proto[1])
            self._str(shorty(r.proto))
            return -1
        if kind == 'f':
            r = parse_field(ref)
            self._str(r.cls); self._str(r.name); self._str(r.type)
            return -1
        raise ValueError(kind)

    def build(self):
        # -- collect all strings first (ref_index has interned them),
        #    plus class defs.
        for c in self.classes:
            self._str(c.name); self._str(c.super)
            for (fname, ftyp, facc) in c.fields:
                self._str(fname); self._str(ftyp)
            for m in c.methods:
                self._str(m.name)
                for p in m.proto[0]:
                    self._str(p)
                self._str(m.proto[1])
                self._str(shorty(m.proto))
                for it in m.code.items:
                    if it[0] == 'insn':
                        _, mn, regs, ref, lit, lab = it
                        if ref is not None:
                            self.ref_index(ref, OP[mn][2])
                            if OP[mn][2] == 'm':
                                r = parse_method(ref)
                                self._str(shorty(r.proto))
                            elif OP[mn][2] == 't':
                                pass

        # -- string ids: sorted by mutf8 content bytes
        strings = sorted(self._str_idx.keys(), key=lambda s: mutf8(s))
        str_id = {s: i for i, s in enumerate(strings)}

        # -- type ids: every descriptor string used as a type
        type_set = set()
        for c in self.classes:
            type_set.add(c.name); type_set.add(c.super)
            for (fname, ftyp, facc) in c.fields:
                type_set.add(ftyp)
            for m in c.methods:
                type_set.update(m.proto[0])
                type_set.add(m.proto[1])
                for it in m.code.items:
                    if it[0] == 'insn':
                        kind = OP[it[1]][2]
                        if kind == 't':
                            type_set.add(it[3])
                        elif kind == 'm':
                            r = parse_method(it[3])
                            type_set.add(r.cls)
                            type_set.update(r.proto[0])
                            type_set.add(r.proto[1])
                        elif kind == 'f':
                            r = parse_field(it[3])
                            type_set.add(r.cls)
                            type_set.add(r.type)
        types = sorted(type_set, key=lambda t: str_id[t])
        type_id = {t: i for i, t in enumerate(types)}

        # -- proto ids
        proto_set = {}
        for c in self.classes:
            for m in c.methods:
                proto_set.setdefault(m.proto, None)
                for it in m.code.items:
                    if it[0] == 'insn' and OP[it[1]][2] == 'm':
                        r = parse_method(it[3])
                        proto_set.setdefault(r.proto, None)
        protos = sorted(proto_set.keys(),
                        key=lambda p: (type_id[p[1]], tuple(type_id[x] for x in p[0])))
        proto_id = {p: i for i, p in enumerate(protos)}

        # -- field ids (defined + referenced)
        field_set = set()
        for c in self.classes:
            for (fname, ftyp, facc) in c.fields:
                field_set.add((c.name, fname, ftyp))
            for m in c.methods:
                for it in m.code.items:
                    if it[0] == 'insn' and OP[it[1]][2] == 'f':
                        r = parse_field(it[3])
                        field_set.add((r.cls, r.name, r.type))
        fields = sorted(field_set, key=lambda f: (type_id[f[0]], str_id[f[1]], type_id[f[2]]))
        field_id = {f: i for i, f in enumerate(fields)}

        # -- method ids (defined + referenced)
        method_set = set()
        for c in self.classes:
            for m in c.methods:
                method_set.add((c.name, m.name, m.proto))
            for m in c.methods:
                for it in m.code.items:
                    if it[0] == 'insn' and OP[it[1]][2] == 'm':
                        r = parse_method(it[3])
                        method_set.add((r.cls, r.name, r.proto))
        methods = sorted(method_set,
                         key=lambda m: (type_id[m[0]], str_id[m[1]], proto_id[m[2]]))
        method_id = {m: i for i, m in enumerate(methods)}

        # -- resolve instruction refs now
        def idx_of(ref, kind):
            if kind == 's':
                return str_id[ref]
            if kind == 't':
                return type_id[ref]
            if kind == 'm':
                r = parse_method(ref)
                return method_id[(r.cls, r.name, r.proto)]
            if kind == 'f':
                r = parse_field(ref)
                return field_id[(r.cls, r.name, r.type)]
            raise ValueError(kind)

        # monkey-patch Code._ref_idx to real resolution
        Code._ref_idx = lambda self, ref, kind: idx_of(ref, kind)

        # ---- lay out data section ----
        # data section starts after header + id tables (compute now: all sets ready)
        data_off = (0x70
                    + 4 * len(strings)
                    + 4 * len(types)
                    + 12 * len(protos)
                    + 8 * len(fields)
                    + 8 * len(methods)
                    + 32 * len(self.classes))
        data = bytearray()

        def align(n):
            while len(data) % n:
                data.append(0)

        # string data items
        str_off = {}
        for s in strings:
            align(1)
            str_off[s] = len(data)
            enc = mutf8(s)
            data += uleb128(utf16_len(s)) + enc + b'\x00'

        # type lists for protos with params
        type_list_off = {}
        for p in protos:
            params = p[0]
            if not params:
                type_list_off[p] = 0
                continue
            align(4)
            type_list_off[p] = len(data)
            data += struct.pack('<I', len(params))
            for t in params:
                data += struct.pack('<H', type_id[t])
            align(4)

        # code items
        code_off = {}
        for c in self.classes:
            for m in c.methods:
                align(4)
                code_off[m] = len(data)
                insns = m.code.assemble()
                n_units = len(insns) // 2
                outs = 0
                for it in m.code.items:
                    if it[0] != 'insn':
                        continue
                    mn, regs = it[1], it[2]
                    fmt = OP[mn][1]
                    if fmt == '35c':
                        outs = max(outs, len(regs))
                    elif fmt == '3rc':
                        outs = max(outs, regs[1])
                data += struct.pack('<HHHHII',
                                    m.code.registers,
                                    m.code.ins,
                                    outs,            # outs_size
                                    0,               # tries_size
                                    0,               # debug_info_off
                                    n_units)
                data += insns
                align(4)

        # class data items
        class_data_off = {}
        for c in self.classes:
            inst_fields = [(fname, ftyp, facc) for (fname, ftyp, facc) in c.fields]
            direct = [m for m in c.methods if m.access & ACC_CONSTRUCTOR or
                      (m.access & ACC_STATIC) or m.name == '<clinit>' or m.name == '<init>']
            virt = [m for m in c.methods if m not in direct]
            align(1)
            class_data_off[c] = len(data)
            data += uleb128(0)                 # static_fields_size
            data += uleb128(len(inst_fields))  # instance_fields_size
            data += uleb128(len(direct))       # direct_methods_size
            data += uleb128(len(virt))         # virtual_methods_size
            # instance fields (sorted by field idx diff)
            prev = 0
            for (fname, ftyp, facc) in sorted(inst_fields,
                                              key=lambda f: field_id[(c.name, f[0], f[1])]):
                fi = field_id[(c.name, fname, ftyp)]
                data += uleb128(fi - prev) + uleb128(facc)
                prev = fi
            # methods
            for group in (direct, virt):
                prev = 0
                for m in sorted(group, key=lambda m: method_id[(c.name, m.name, m.proto)]):
                    mi = method_id[(c.name, m.name, m.proto)]
                    data += uleb128(mi - prev) + uleb128(m.access) + uleb128(data_off + code_off[m])
                    prev = mi

        # map list
        align(4)
        map_off = len(data)
        # (type, size, offset) entries, filled after we know absolute offsets
        map_entries = []

        # ---- compute absolute offsets (data_off computed above) ----
        header_size = 0x70
        off = header_size
        string_ids_off = off; off += 4 * len(strings)
        type_ids_off = off; off += 4 * len(types)
        proto_ids_off = off; off += 12 * len(protos)
        field_ids_off = off; off += 8 * len(fields)
        method_ids_off = off; off += 8 * len(methods)
        class_defs_off = off; off += 32 * len(self.classes)
        assert off == data_off, (off, data_off)

        # rebuild data with absolute offsets baked in? data holds relative offsets;
        # final = data_off + rel
        # We need code offsets in class_data (already relative), map offsets must be absolute.
        map_entries.append((0x0000, 1, 0))                       # header
        if strings:
            map_entries.append((0x0001, len(strings), string_ids_off))
        if types:
            map_entries.append((0x0002, len(types), type_ids_off))
        if protos:
            map_entries.append((0x0003, len(protos), proto_ids_off))
        if fields:
            map_entries.append((0x0004, len(fields), field_ids_off))
        if methods:
            map_entries.append((0x0005, len(methods), method_ids_off))
        if self.classes:
            map_entries.append((0x0006, len(self.classes), class_defs_off))
        map_entries.append((0x2002, len(strings), data_off + str_off[strings[0]]))
        tl_items = [p for p in protos if type_list_off[p]]
        if tl_items:
            map_entries.append((0x1001, len(tl_items), data_off + type_list_off[tl_items[0]]))
        all_code = [m for c in self.classes for m in c.methods]
        if all_code:
            first_code = min(code_off[m] for m in all_code)
            map_entries.append((0x2001, len(all_code), data_off + first_code))
        if self.classes:
            first_cd = min(class_data_off.values())
            map_entries.append((0x2000, len(self.classes), data_off + first_cd))
        map_entries.append((0x1000, 1, data_off + map_off))

        map_entries.sort(key=lambda e: e[2])
        data += struct.pack('<I', len(map_entries))
        for (t, sz, o) in map_entries:
            data += struct.pack('<HHII', t, 0, sz, o)

        # ---- id tables ----
        id_tables = bytearray()
        for s in strings:
            id_tables += struct.pack('<I', data_off + str_off[s])
        for t in types:
            id_tables += struct.pack('<I', str_id[t])
        for p in protos:
            params, ret = p
            id_tables += struct.pack('<III', str_id[shorty(p)], type_id[ret],
                                     data_off + type_list_off[p] if params else 0)
        for (cls, name, typ) in fields:
            id_tables += struct.pack('<HHHH', type_id[cls], type_id[typ], str_id[name], 0)
        for (cls, name, proto) in methods:
            id_tables += struct.pack('<HHI', type_id[cls], proto_id[proto], str_id[name])
        for c in self.classes:
            id_tables += struct.pack('<IIIIIIII',
                                     type_id[c.name],
                                     c.access,
                                     type_id[c.super] if c.super else NO_INDEX,
                                     0,                # interfaces_off
                                     NO_INDEX,         # source_file_idx
                                     0,                # annotations_off
                                     data_off + class_data_off[c],
                                     0)                # static_values_off

        # ---- file ----
        file_size = header_size + len(id_tables) + len(data)
        header = bytearray()
        header += b'dex\n035\x00'
        header += struct.pack('<I', 0)            # checksum (filled later)
        header += b'\x00' * 20                    # signature (filled later)
        header += struct.pack('<I', file_size)
        header += struct.pack('<I', 0x70)         # header_size
        header += struct.pack('<I', 0x12345678)   # endian_tag
        header += struct.pack('<II', 0, 0)        # link_size, link_off
        header += struct.pack('<I', data_off + map_off)
        header += struct.pack('<II', len(strings), string_ids_off)
        header += struct.pack('<II', len(types), type_ids_off)
        header += struct.pack('<II', len(protos), proto_ids_off)
        header += struct.pack('<II', len(fields), field_ids_off)
        header += struct.pack('<II', len(methods), method_ids_off)
        header += struct.pack('<II', len(self.classes), class_defs_off)
        header += struct.pack('<II', len(data), data_off)
        assert len(header) == 0x70

        blob = bytes(header) + bytes(id_tables) + bytes(data)
        assert len(blob) == file_size
        # signature: sha1 of everything after the signature field
        sig = hashlib.sha1(blob[32:]).digest()
        blob = blob[:12] + sig + blob[32:]
        # checksum: adler32 of everything after the checksum field
        cksum = zlib.adler32(blob[12:]) & 0xFFFFFFFF
        blob = blob[:8] + struct.pack('<I', cksum) + blob[12:]
        return blob
