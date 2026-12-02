
import re
import json
import ast 


def normalize(text: str) -> str:
    return " ".join(text.lower().strip().split())

def extract_wrapped_content(response: str, wrapper: dict) -> str:
    if not wrapper:
        return response.strip()

    if response.strip().startswith(wrapper["in"]) and response.strip().endswith(wrapper["out"]):
        return response.strip()[len(wrapper["in"]):-len(wrapper["out"])].strip()

    return response.strip()

def extract_wrapped_content_only(response: str, wrapper: dict) -> str:
    if not isinstance(response, str):
        return ""

    if not wrapper or not wrapper.get("in") or not wrapper.get("out"):
        return response.strip()

    match = re.search(
        rf"{wrapper.get("in")}(.*?){wrapper.get("out")}",
        response,
        flags = re.IGNORECASE | re.DOTALL
    )
    if match:
        return match.group(1).strip()
    return response.strip()

def extract_markdown_formatting(response: str) -> str:
    if not isinstance(response, str):
        return ""

    response = response.strip()

    match = re.search(
        r"```(?:json|python|py)?[ \t]*\r?\n?(.*?)```",
        response,
        flags=re.IGNORECASE | re.DOTALL
    )

    if match:
        return match.group(1).strip()

    return response

def parse_json_response(response: str, wrapper: dict):
    extracted = extract_wrapped_content_only(response, wrapper)
    extracted = extract_markdown_formatting(extracted)

    try:
        return json.loads(extracted), None
    except (json.JSONDecodeError, TypeError) as error:
        return None, str(error)

def normalise_json(value, cases: bool = True):
    if isinstance(value, str):
        value = " ".join(value.strip().split())
        return value.casefold() if cases else value
    if isinstance(value, list):
        return [
            normalise_json(item, cases=cases)
            for item in value]
    if isinstance(value, dict):
        return {
            key: normalise_json(item, cases=cases)
            for key, item in value.items()}
    return value

def get_expected_json(response):
    if isinstance(response, str):
        return json.loads(response)
    return response

def valid_json(response: str, wrapper: dict) -> bool:
    parsed, parse_error = parse_json_response(response, wrapper)
    return parse_error is None

def evaluate_json_object(response: str, wrapper: dict) -> bool:
    parsed, parse_error = parse_json_response(response, wrapper)
    return parse_error is None and isinstance(parsed, dict)

def json_accuracy(response: str, expected: dict, wrapper: dict, cases: bool = True) -> tuple[bool, float]:
    parsed, parse_error = parse_json_response(response, wrapper)

    if parse_error is not None or not isinstance(parsed, dict):
        return False, 0.0

    
    expected = get_expected_json(expected)

    if not isinstance(expected, dict):
        return False, 0.0
    if not expected:
        return True, 1.0

    correct = 0

    for key, item in expected.items():
        if key not in parsed: 
            continue

        received = normalise_json(parsed[key], cases)
        item = normalise_json(item, cases)

        if received == item:
            correct += 1

    return True, correct / len(expected)

def json_missing(response: str, expected: dict | list[str], wrapper: dict) -> tuple[bool, float]:
    parsed, parse_error = parse_json_response(response, wrapper)

    if parse_error is not None or not isinstance(parsed, dict):
        return False, 0.0

    if not expected:
        return True, 1.0

    missing = [key for key in expected if key not in parsed]

    return True, 1.0 if not missing else 0.0

def json_completeness(response: str, expected: dict | list[str], wrapper: dict) -> tuple[bool, float]:
    parsed, parse_error = parse_json_response(response, wrapper)
    
    if parse_error is not None or not isinstance(parsed, dict):
        return False, 0.0

    if not expected:
        return True, 1.0

    present = sum(1 for key in expected if key in parsed)

    return True, present / len(expected)

def max_json_size(response: str, limit: int, wrapper: dict) -> bool:
    parsed, parse_error = parse_json_response(response, wrapper)
    
    return len(parsed) <= limit

def json_unexpected(response: str, expected: dict, wrapper: dict, allowed_extra: set[str] = set()):
    parsed, parse_error = parse_json_response(response, wrapper)
    
    if parse_error is not None or not isinstance(parsed, dict):
        return True, 0.0

    if not expected:
        return True, 1.0
    
    unexpected = [key for key in parsed if key not in expected and key not in allowed_extra]

    return True, 1.0 if not unexpected else 0.0

def json_schema(response: str, expected: dict, wrapper: dict, allowed_extra: set[str] = set()) -> tuple[bool, float]:
    valid = evaluate_json_object(response, wrapper)

    if not valid:
        return False, 0.0

    missing, miss_score = json_missing(response, expected, wrapper)
    unexpected, unex_score = json_unexpected(response, expected, wrapper, allowed_extra)

    if not missing or not unexpected:
        return False, 1.0

    return True, miss_score * unex_score


def exact_json(response: str, expected: dict | str, wrapper: dict | None) -> bool:
    parsed, parse_error = parse_json_response(response, wrapper)
    if parse_error is not None:
        return False
    try:
        expected = get_expected_json(expected) 
    except (json.JSONDecodeError, TypeError):
        return False

    return expected == parsed

def syntax_check(response: str) -> bool:
    code = extract_markdown_formatting(response)
    try:
        print("Extracted code:", repr(code))
        print("Extracted type:", type(code))
        ast.parse(code)
        return True
    except (SyntaxError, TypeError):
        return False

def required_funcs(response: str, func_names: list | str) -> tuple[bool, float]:
    code = extract_markdown_formatting(response)
    if not func_names:
        return True, 1.0
    if isinstance(func_names, str):
        func_names = [func_names]
    try:
        parsed_code = ast.parse(code)
        score = 0.0
        weight = 1.0 / len(func_names) if func_names else 1.0
        funcs = {node.name for node in ast.walk(parsed_code) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for func in funcs:
            if func in func_names:
                score += weight
        return True, score
    except SyntaxError:
        return False, 0.0

def required_loops(response: str, loops: dict) -> tuple[bool, float]:
    code = extract_markdown_formatting(response)
    try:
        if loops == {} or loops is None:
            raise ValueError(f"Evaluation: No loops to compare on.")
        parsed_code = ast.parse(code)
        found = {
            "for" : 0,
            "while" : 0
        }
        for node in ast.walk(parsed_code):
            if isinstance(node, ast.For):
                found["for"] += 1
            elif isinstance(node, ast.While):
                found["while"] += 1
        if (found["for"] <= loops["for"] and found["while"] <= loops["while"]):
            return True, 1.0
        return True, 0.0
    except (SyntaxError, ValueError):
        return False, 0.0

def execute_response_code(response: str, target_name: str, args, expected_output) -> bool:
    code = extract_markdown_formatting(response)
    try:
        parsed_code = ast.parse(code)
        code_object = compile(parsed_code, filename = "try_code", mode= "exec")
        namespace = {}
        exec(code_object, namespace) ## DANGER do not give it bad prompts, I havent isolated the system.

        func_to_run = namespace.get(target_name)
        if not callable(func_to_run):
            print("Evaluation: Expected output: No callable")
            return False
        result = func_to_run(*args)
        return result == expected_output

    except Exception:
        print("Evaluation: Expected output: Exception")
        return False

def wrap(text: str, wrapper: dict):
    return "".join([wrapper["in"], text, wrapper["out"]])

def exact_match(response: str, expected: str, wrapper: dict) -> bool:
    if wrapper:
        extracted = extract_wrapped_content_only(response, wrapper)
    return extracted.strip().lower() == expected.strip().lower()

def normalized_matching(response: str, expected: str, wrapper: dict) -> float:
    if wrapper:
        extracted = extract_wrapped_content_only(response, wrapper)
    return float(normalize(extracted) == normalize(expected))

def keywords(response: str, keywords: list[str]) -> bool:
    return all(keyword.lower() in response.lower() for keyword in keywords)

def max_word_count(response: str, wrapper: dict, limit: int) -> bool:
    if wrapper:
        extracted = extract_wrapped_content_only(response, wrapper)
    return len(extracted.split()) <= limit 

def min_word_count(response: str, wrapper: dict, limit: int) -> bool:
    if wrapper:
        extracted = extract_wrapped_content_only(response, wrapper)
    return len(extracted.split()) >= limit 

def pattern_recognition(response: str, pattern: str) -> bool:
    return bool(re.search(pattern, response))

def evaluate_response(prompt: dict, response: str, baseline: dict | None) -> dict: 
    if not isinstance(response, str) or baseline is None:
        print("Evaluation: evaluate_response: Skipped evaluation.")
        return {
                "expectance" : None,
                "evaluations" : {},
                "overall_score" : None,
                "status" : "Skipped"
            }
    expected_answer = prompt.get("expected", None)
    wrapper = baseline.get("wrapper", None) if baseline else None
    score_criterions = baseline.get("criterions", None)
    result = {
        "expectance" : None,
        "evaluations" : {},
        "overall_score" : None, 
        "status" : "Pending"
    }

    if expected_answer is not None and baseline.get("expected_answers", False):
        result["expectance"] = normalized_matching(response, expected_answer, wrapper)

    if score_criterions: 

        total_score = 0
        total_weight = 0

        print("")
        for name, criterion in score_criterions.items():
            print(f" - Testing {name}.")
            evaluations = []
            weight = criterion.get("weight", 0.0)

            for evaluator in criterion.get("evaluators", []):
                evaluation = run_evaluation(evaluator, response, prompt, expected_answer, wrapper)
                print(f"Test: {evaluation.get("type")} -> {evaluation.get("score")}")
                evaluations.append(evaluation)

            if not evaluations:
                print("Evaluation: No evaluators.\n")
                criterion_score = 0.0
                
            else:
                criterion_score = sum(evaluation.get("score", 0.0) for evaluation in evaluations) / len(evaluations)
            
            weighted_score = criterion_score * weight
            result["evaluations"][name] = evaluations

            total_score += weighted_score
            total_weight += weight


            print(f"Score: {criterion_score} * {weight} = {weighted_score}\n")
            
        if total_weight > 0:
            result["overall_score"] = total_score / total_weight
            result["status"] = "complete"
            print(f"Overall score: {result["overall_score"]}")
        else:
            result["status"] = "No evaluators"

    return result

def run_evaluation(evaluator: dict, response: str, prompt: dict, expected_answer: str, wrapper: dict) -> dict:
    evaluator_type = evaluator["type"]

    match evaluator_type:
        case "exact_match":
            target = (expected_answer if evaluator.get("target") == "expected_answer" else evaluator.get("target", ""))
            result = exact_match(response, target, wrapper)

        case "normalized_match":
            target = (expected_answer if evaluator["target"] == "expected_answer" else evaluator["target"])
            result = normalized_matching(response, target, wrapper)

        case "keywords":
            result = keywords(response, evaluator["keywords"])

        case "max_word_count":
            result = max_word_count(response, wrapper,  evaluator["limit"])

        case "min_word_count":
            result = min_word_count(response, wrapper, evaluator["limit"])
        
        case "pattern":
            result = pattern_recognition(response, evaluator["pattern"])

        case "json_valid":
            result = valid_json(response, wrapper)

        case "exact_json":
            result = exact_json(response, expected_answer, wrapper)

        case "json_object":
            result = evaluate_json_object(response, wrapper)

        case "json_accuracy":
            expected = prompt.get("evaluation", {}).get("values", {})
            result = json_accuracy(response, expected, wrapper, cases= prompt.get("evaluation", {}).get("cases", True))

        case "json_missing":
            expected = prompt.get("evaluation", {}).get("keys", [])
            result = json_missing(response, expected, wrapper)

        case "json_completeness":
            expected = prompt.get("evaluation", {}).get("keys", [])
            result = json_completeness(response, expected, wrapper)

        case "json_unexpected":
            expected = prompt.get("evaluation", {}).get("keys", [])
            result = json_unexpected(response, expected, wrapper, allowed_extra= prompt.get("evaluation", {}).get("allowed_extra_keys", set()))

        case "max_json_size":
            limit = prompt.get("evaluation", {}).get("limit", 1000)
            result = max_json_size(response, limit, wrapper)

        case "json_schema":
            expected = prompt.get("evaluation", {}).get("expected_json", expected_answer)
            result = json_schema(response, expected, wrapper, allowed_extra= prompt.get("evaluation", {}).get("allowed_extra_keys", set()))

        case "syntax_check":
            result = syntax_check(response)

        case "required_funcs":
            result = required_funcs(response, prompt.get("evaluation", {}).get("target_func", ""))

        case "required_loops":
            loops = prompt.get("evaluation", {}).get("loops", None)
            result = required_loops(response, loops)

        case "execute_response_code":
            prompt_evaluation = prompt.get("evaluation", {})

            target_func = prompt_evaluation.get("target_func")
            test_cases = prompt_evaluation.get("test_cases", [])

            if not target_func or not test_cases:
                result = False
            else:
                passed_tests = 0

                for test_case in test_cases:
                    res = execute_response_code(
                        response= response,
                        target_name= target_func,
                        args= test_case["arguments"],
                        expected_output= test_case["expected_output"]
                    )
                    if res:
                        passed_tests += 1
                result = (True, passed_tests / len(test_cases))
        
        case _:
            raise ValueError(f"Evaluation: run_evaluation: Unknown evaluator type {evaluator_type}")

    return {
        "type" : evaluator_type,
        "result_valid" : True if isinstance(result, bool) else result[0],
        "score" : (1.0 if result else 0.0) if isinstance(result, bool) else result[1]
    }
