# K230 视觉应用示例（被 ApeLock 加密的业务代码）
DEVICE = "K230-CAM-01"

def sum_squares(n):
    total = 0
    for i in range(n):
        total += i * i
    return total

def greet(name):
    return "hello " + name + " from " + DEVICE

print(greet("CanMV"))
print("sum:", sum_squares(100))
