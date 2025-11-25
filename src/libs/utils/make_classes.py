from datetime import datetime


def make_classes():
    """Define three classes inside this function as specified.

    This function does not return the classes; it defines them and runs
    the checks/assertions internally to validate correctness.
    """

    class Task:
        def __init__(self, start_time: datetime):
            # Save start_time and initialize results to None
            self.start_time = start_time
            self.results = None

        def run(self, *args, **kwargs):
            # Must raise an exception when called
            raise Exception("Task.run() must be implemented by subclasses")

        def __lt__(self, other):
            # Compare tasks by start_time for sorting
            return self.start_time < other.start_time

    class ListSum(Task):
        def run(self, *args):
            # Sum arbitrary integers and store in results
            self.results = sum(int(x) for x in args)
            return self.results

    class ListAverage(Task):
        def run(self, *args):
            # Average arbitrary integers and store in results
            values = [int(x) for x in args]
            self.results = sum(values) / len(values) if values else None
            return self.results

    # Perform internal validation per the original requirements
    from datetime import datetime as _dt

    t1 = Task(_dt.now())
    try:
        t1.run()
        raise Exception("You didn't generate an exception!")
    except Exception as e:
        if str(e) == "You didn't generate an exception!":
            raise e

    j1 = ListSum(_dt(2020, 1, 1, 0, 0, 0))
    j2 = ListAverage(_dt(2020, 6, 1, 0, 0, 0))
    jobs = [j2, j1]
    jobs.sort()
    j1.run(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
    j2.run(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)

    assert j1.results == 55
    assert j2.results == 5.5
    assert jobs == [j1, j2]


__all__ = ["make_classes"]
