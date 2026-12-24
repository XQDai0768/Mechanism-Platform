"""Keep bytes separate from JSON, and materialize only each node's mapped files."""

from run_files import MAX_TOTAL, RunFiles, local_file


class FlowFiles:
    def __init__(self, external=None):
        self.values = {}
        if external:
            for (_, field), item in external.attachments.items():
                self.values["input." + field] = item
        self.total = 0

    @classmethod
    def from_package(cls, root, fields, data):
        files = RunFiles(dict(inputs=fields, outputs=[]))
        for field in files.inputs:
            if field not in data:
                continue
            relative = data[field]
            folder = "samples" if relative.startswith("samples/") else "inputs"
            path = local_file(root, relative, folder)
            files.add("input", field, path.name, path.read_bytes())
        return cls(files)

    def invoke(self, node, card, inputs, calculate):
        files = RunFiles(card)
        if not files.inputs and not files.outputs:
            return calculate(inputs, None)
        for field in files.inputs:
            if field not in inputs:
                continue
            item = self.values.get(node.inputs[field])
            if item is None:
                raise ValueError(f"缺少文件 {field}")
            del inputs[field]
            files.upload(inputs, field, item["name"], item["content"])
        result = calculate(inputs, files)
        for (side, field), item in files.attachments.items():
            if side == "output":
                self.total += len(item["content"])
                if self.total > MAX_TOTAL:
                    raise ValueError("组合中间文件合计不能超过 32 MiB")
                self.values[node.id + "." + field] = item
        return result

    def finish(self, graph, output, root=None):
        public = {}
        total = 0
        for alias, source in graph.outputs.items():
            item = self.values.get(source)
            if item is None:
                continue
            total += len(item["content"])
            if total > MAX_TOTAL:
                raise ValueError("最终输出文件合计不能超过 32 MiB")
            relative = f"outputs/{alias}/{item['name']}"
            if root is not None:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(item["content"])
            output[alias] = relative
            public[alias] = item
        return public
