"""Execute trusted test code locally; model-generated code requires Docker."""

import asyncio
import os
from pathlib import Path
import sys

from src.utils.python_exec_container import PythonExecContainer


class LocalPython:
    def __init__(self, directory, datasets, *, allow_execution=True):
        self.directory = Path(directory)
        self.datasets = datasets
        self.executions = []
        self.allow_execution = allow_execution

    def get_dataset_inventory(self):
        return [{key: value for key, value in item.items() if key != "description"}
                for item in self.datasets]

    def describe_dataset(self, filename):
        return next((item["description"] for item in self.datasets
                     if item["filename"] == filename), None)

    async def run_code(self, code):
        assert self.allow_execution, "Live model-generated code requires the Docker fixture"
        directory = self.directory / f"execution-{len(self.executions)}"
        directory.mkdir()
        execution = {"code": code}
        self.executions.append(execution)
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-c", code, cwd=directory,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
                 "MPLBACKEND": "Agg", "MPLCONFIGDIR": str(self.directory / ".matplotlib")},
        )
        try:
            async with asyncio.timeout(60):
                stdout, stderr = await process.communicate()
        except BaseException:
            if process.returncode is None:
                process.kill()
            await process.wait()
            raise
        result = {
            "exit_code": process.returncode,
            "stdout": stdout.decode(), "stderr": stderr.decode(),
            "files": {path.name: {"bytes": path.read_bytes(), "description": "test artifact"}
                      for path in directory.iterdir() if path.is_file()},
        }
        execution["result"] = result
        return result


class RecordedSandbox:
    def __init__(self, sandbox):
        self.sandbox = sandbox
        self.executions = []

    def get_dataset_inventory(self):
        return self.sandbox.get_dataset_inventory()

    def describe_dataset(self, filename):
        return self.sandbox.describe_dataset(filename)

    async def run_code(self, code):
        result = await self.sandbox.run_code(code)
        self.executions.append({"code": code, "result": result})
        return result
