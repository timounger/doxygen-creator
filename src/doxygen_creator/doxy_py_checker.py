"""!
********************************************************************************
@file   doxy_py_checker.py
@brief  Check parameter and return value for valid doxygen specification in python files.
********************************************************************************
"""

import os
import sys
import logging
import argparse
import ast

log = logging.getLogger(__name__)

DEFAULT_PATH = "./"
IGNORE_PARAMS = ["self", "cls"]
PARAM_DOC_PREFIX = "@param"
RETURN_DOC_PREFIX = "@return"
INIT_FUNCTION = "__init__"
ABSTRACT_DECORATOR = "abstractmethod"


class DoxyPyChecker:
    """!
    @brief Doxygen documentation checker class.
    @param path : Check python files located in this path
    @param exclude_folders : list of folder names to exclude from check
    @param print_checked_files : status if checked files should print
    @param check_typing : status if missing type hints should be reported
    """

    def __init__(self, path: str | None = None, exclude_folders: list[str] | None = None, print_checked_files: bool = True,
                 check_typing: bool = False):
        self.warnings: list[str] = []
        if path is not None:
            self.path = path
        else:
            self.path = DEFAULT_PATH
        self.exclude_folders = exclude_folders or []
        self.print_checked_files = print_checked_files
        self.check_typing = check_typing

    def run_check(self) -> list[str]:
        """!
        @brief Run doxygen checker.
        @return list of findings
        """
        findings = []
        py_files = self.get_files()
        for file in py_files:
            if self.print_checked_files:
                log.info("Check docs for file: %s", file)
            findings += self.check_file(file)

        # print result
        if findings:
            log.warning("Found %s Function with Warnings in %s files.", len(findings), len(py_files))
            for text in findings:
                log.warning(text)
        else:
            log.info("All functions correctly documented.")

        return findings

    def get_files(self) -> list[str]:
        """!
        @brief Get all python files in folder and subfolders.
        @return list of all files
        """
        py_files = []
        for root, dirs, files in os.walk(self.path):
            dirs[:] = [d for d in dirs if os.path.basename(d) not in self.exclude_folders]
            for f in files:
                _, file_type = os.path.splitext(f)
                if file_type == ".py":
                    fullpath = os.path.join(root, f)
                    py_files.append(fullpath)
        return py_files

    def get_doc_params(self, docstring: str, findings: list[str]) -> set[str]:
        """!
        @brief Get documented parameters from docstring.
        @param docstring : docstring of class
        @param findings : list to add doc warnings
        @return collection with documented parameters
        """
        documented_params = set()
        for line in docstring.splitlines():
            if line.lstrip().startswith(PARAM_DOC_PREFIX):
                param_parts = line.split()
                if len(param_parts) >= 2:  # minimum two names: @param, param_name
                    param_name = param_parts[1].rstrip(":")
                    if param_name in documented_params:
                        findings.append(f"{param_name} is documented multiple times")
                    else:
                        documented_params.add(param_name)
                else:
                    findings.append(f"No parameter name found. Line content '{line}'")
        return documented_params

    def is_template(self, func_def: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        """!
        @brief Check if a function is only a template that is implemented by the derived classes.
        @param func_def : function definition
        @return True for abstract methods and functions that only raise an exception
        """
        for decorator in func_def.decorator_list:
            name = decorator.attr if isinstance(decorator, ast.Attribute) else getattr(decorator, "id", None)
            if name == ABSTRACT_DECORATOR:
                return True
        body = func_def.body[1:] if ast.get_docstring(func_def) is not None else func_def.body
        return len(body) == 1 and isinstance(body[0], ast.Raise)

    def check_return(self, func_def: ast.FunctionDef | ast.AsyncFunctionDef, docstring: str) -> list[str]:
        """!
        @brief Check for documented return value.
        @param func_def : function definition
        @param docstring : docstring of function
        @return list of return findings in function
        """
        findings = []
        doc_has_return = RETURN_DOC_PREFIX in docstring
        func_has_return: bool | None = False  # True: need doc, False: no doc, None: optional doc
        for node in ast.walk(func_def):
            if isinstance(node, ast.Return) and node.value is not None:  # function has no return None
                func_has_return = True
                break
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and (node.func.attr == "exit"):
                module = node.func.value
                if isinstance(module, ast.Name) and (module.id == "sys"):
                    func_has_return = None  # documentation of "sys.exit" is optional
        if not func_has_return and self.is_template(func_def):
            func_has_return = None  # the documentation describes the return value of the derived classes
        if func_has_return is not None:
            if doc_has_return != func_has_return:
                if func_has_return:
                    findings.append("Return type is not documented")
                else:
                    findings.append("Return type is documented but not used")
        if self.check_typing and func_has_return:
            return_annotation = ast.unparse(func_def.returns).strip() if func_def.returns else None
            if return_annotation is None:
                findings.append("Return type has no typing")
        return findings

    def check_function(self, func_def: ast.FunctionDef | ast.AsyncFunctionDef, class_docstring: str | None = None) -> list[str]:
        """!
        @brief Check function.
        @param func_def : function definition
        @param class_docstring : docstring of class
        @return list of findings in function
        """
        findings: list[str] = []
        docstring = ast.get_docstring(func_def) or class_docstring
        if docstring:
            # Get documented parameters and check for duplicate documentation
            documented_params = self.get_doc_params(docstring, findings)
            named_args = func_def.args.posonlyargs + func_def.args.args + func_def.args.kwonlyargs

            # Check that all functional parameters are documented
            for arg in named_args:
                if arg.arg not in IGNORE_PARAMS:
                    if arg.arg not in documented_params:
                        findings.append(f"{arg.arg} is not documented")
                    if self.check_typing and arg.annotation is None:
                        findings.append(f"{arg.arg} has no typing")

            # Check that the documented parameters are present
            all_args = [arg.arg for arg in named_args]
            if func_def.args.vararg:
                all_args.append(func_def.args.vararg.arg)
            if func_def.args.kwarg:
                all_args.append(func_def.args.kwarg.arg)
            for documented_param in documented_params:
                if documented_param not in all_args:
                    findings.append(f"{documented_param} is documented but not used")

            # Check that the function return is correctly specified
            findings += self.check_return(func_def, docstring)

        return findings

    def check_file(self, file_path: str) -> list[str]:
        """!
        @brief Check file for missing parameter description.
        @param file_path : file name
        @return list of findings in file
        """
        with open(file_path, mode="r", encoding="utf-8") as file:
            code = file.read()

        tree = ast.parse(code)

        file_findings = []
        for node in ast.walk(tree):
            func_def = None
            check_findings = []
            if isinstance(node, ast.ClassDef):
                class_docstring = ast.get_docstring(node)
                for subnode in node.body:
                    if isinstance(subnode, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if subnode.name == INIT_FUNCTION:
                            func_def = subnode
                            check_findings = self.check_function(func_def, class_docstring)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_def = node
                check_findings = self.check_function(func_def)

            # print findings
            function_finding = ""
            if func_def and check_findings:
                function_finding = f"{file_path}:{func_def.lineno} {func_def.name}"
            for warning in check_findings:
                function_finding += f"\n  {warning}"

            if function_finding:
                file_findings.append(function_finding)

        return file_findings


def get_cmd_args(argv: list[str] | None = None) -> argparse.Namespace:
    """!
    @brief Define CMD arguments.
    @param argv : command line arguments (None: use sys.argv)
    @return argument parser.
    """
    parser = argparse.ArgumentParser(description="Check doxygen documentation of python files.",
                                     formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("-p", "--path",
                        type=str,
                        default=DEFAULT_PATH,
                        help="path to check for python files")
    parser.add_argument("-e", "--exclude",
                        nargs="*",
                        default=[".venv"],
                        help="folder names to exclude from check")
    parser.add_argument("-t", "--typing",
                        action="store_true",
                        help="report missing type hints")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """!
    @brief Command line entry point.
    @param argv : command line arguments (None: use sys.argv)
    @return exit code: 0 no findings; 1 findings exist
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = get_cmd_args(argv)
    doxy_checker = DoxyPyChecker(path=args.path, exclude_folders=args.exclude, check_typing=args.typing)
    return 1 if doxy_checker.run_check() else 0


if __name__ == "__main__":
    sys.exit(main())
