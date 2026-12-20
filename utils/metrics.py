import inspect
from time import perf_counter
from functools import wraps

def cronometer(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        start = perf_counter()

        if inspect.iscoroutinefunction(func):
            async def wait_and_measure_time():
                try:
                    return await func(*args, **kwargs)
                except Exception as ex:
                    print(f"An error ocurred: {ex} - in {cronometer.__name__} function")
                finally:
                    print(f"{func.__name__} seconds: {perf_counter() - start:.4f}s")
            return wait_and_measure_time()

        result = None
        try:
            result = func(*args, **kwargs)
        except Exception as ex:
            print(f"An error occurred: {ex} - in {cronometer.__name__} function")
            raise
        finally:
            print(f"{func.__name__} seconds: {perf_counter() - start:.4f}s")
        return result
    return wrapper